# -*- coding: utf-8 -*-
"""AstrBot plugin: Companion / 予其真实 panel.

Two modes:
- ``source_mode=plugin`` (default): the plugin owns a portable state engine in
  its plugin_data directory; the heartbeat advances it and owner chat updates
  mood/activity/memory/growth.
- ``source_mode=external``: read an existing state directory (for example the
  owner's own bot), start the panel read-only against it, and leave commands to
  that bot's existing heartbeat. No engine/chat writes.
"""
from __future__ import annotations

import asyncio
import inspect
import os
import re
import socket
import subprocess
import sys
import threading
import time
from pathlib import Path

from astrbot.api import logger
from astrbot.api.event import AstrMessageEvent, filter
from astrbot.api.star import Context, Star, StarTools

from .engine import heartbeat_start, on_message as engine_on_message, seed
from .engine import inject
from .engine import intimacy as intimacy_mod
from .engine import modules as modules_mod
from .engine import proactive_service
from .engine import reality_import
from .engine import template as persona_templates
from .engine import template_edit
from .engine.paths import (
    ENV_DATA_DIR,
    ENV_EXTERNAL_DATA_DIR,
    ENV_RUNTIME_DIR,
    resolve_path,
)
from .engine.store import Store
from .memory import binding

try:
    from .memory.hooks import MemoryHooks
except Exception:  # noqa: BLE001
    MemoryHooks = None

try:
    from .memory.core import Core as MemoryCore
except Exception:  # noqa: BLE001 - 记忆坏了不能挡住插件
    MemoryCore = None

PLUGIN_NAME = "astrbot_plugin_companion"
PANEL_HOST = "127.0.0.1"


def _free_port(start):
    for port in range(start, start + 20):
        with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
            try:
                sock.bind((PANEL_HOST, port))
                actual = sock.getsockname()[1]
                return actual if actual else port
            except OSError:
                continue
    return None


class CompanionPlugin(Star):
    def __init__(self, context: Context, config: dict | None = None):
        super().__init__(context)
        self.cfg = config or {}
        self.enabled = bool(self.cfg.get("enabled", True))
        default_plugin_dir = Path(str(StarTools.get_data_dir(PLUGIN_NAME)))
        self.plugin_dir = resolve_path(
            self.cfg.get("runtime_dir"),
            ENV_RUNTIME_DIR,
            default_plugin_dir,
            base=default_plugin_dir,
        )
        self.plugin_dir.mkdir(parents=True, exist_ok=True)
        plugin_state_dir = resolve_path(
            self.cfg.get("data_dir"),
            ENV_DATA_DIR,
            default_plugin_dir,
            base=default_plugin_dir,
        )

        # Persona templates: user copy wins, packaged defaults are the fallback.
        # Nothing about name/gender/age is hard-coded here.
        pkg_persona = Path(__file__).resolve().parent / "templates" / "persona"
        user_persona = self.plugin_dir / "persona"
        self.persona_dir = (
            user_persona if (user_persona / "example.json").is_file() else pkg_persona
        )
        self.templates = persona_templates.load(self.persona_dir)
        if self.templates.get("_warnings"):
            logger.warning(
                "[companion] persona template issues: %s",
                "; ".join(self.templates["_warnings"]),
            )
        self.pronoun = persona_templates.pronoun(self.templates)

        self.profile = {
            # key stays "her_name" for panel compatibility; the value comes from
            # persona_name / her_name (legacy) / template, in that order.
            "her_name": persona_templates.resolve_name(self.cfg, self.templates),
            "owner_name": str(self.cfg.get("owner_name") or "你")[:40],
            "title": str(self.cfg.get("title") or "予其真实")[:40],
            "subtitle": "COMPANION · STATE",
            "pronoun": self.pronoun,
        }
        self.templates['_persona_name'] = self.profile['her_name']
        raw_owner_ids = str(self.cfg.get("owner_ids") or "")
        self.owner_ids = tuple(dict.fromkeys(
            part.strip()
            for part in raw_owner_ids.replace(";", ",").split(",")
            if part.strip()
        ))
        self.chat_events = bool(self.cfg.get("chat_events", True))
        self.chat_owner_only = bool(self.cfg.get("chat_owner_only", True))
        self.chat_private_only = bool(self.cfg.get("chat_private_only", True))
        self.chat_memory = bool(self.cfg.get("chat_memory", True))
        self.chat_memory_interval = max(10, int(self.cfg.get("chat_memory_interval") or 120))
        self.chat_growth = bool(self.cfg.get("chat_growth", True))
        self._engine_lock = threading.Lock()
        self._stop = threading.Event()
        self._thread = None
        self._panel = None
        self._panel_log = None
        self.port = int(self.cfg.get("port") or 8766)

        source_mode = str(self.cfg.get("source_mode") or "plugin").strip().lower()
        external_dir = resolve_path(
            self.cfg.get("external_data_dir"),
            ENV_EXTERNAL_DATA_DIR,
            None,
            base=default_plugin_dir,
        )
        self.external = source_mode == "external"
        if self.external:
            if external_dir is None or not external_dir.is_dir():
                logger.warning(
                    "[companion] external_data_dir invalid: %s; fallback to plugin mode",
                    external_dir or "",
                )
                self.external = False
            else:
                self.state_dir = external_dir
        if not self.external:
            self.state_dir = plugin_state_dir

        # 每个模块都可以单独关掉：关掉就不加载、不注册、不判定。
        # 模块开关与默认值集中在 engine/modules.py：私密模块缺键必须默认关
        self.modules = modules_mod.resolve(self.cfg)
        # 主动私聊会真的发消息：缺键一律关，必须显式打开 proactive_enabled。
        self.modules["proactive"] = bool(self.cfg.get("proactive_enabled", False))

        self.features = {
            "memory": bool(self.cfg.get("memory_enabled", True)),
            "memory_edit": False,
            "sim": bool(self.cfg.get("sim_enabled", True))
            and (Path(__file__).resolve().parent / "sim" / "sim_her.py").is_file(),
            "commands": True,
            "emotion": self.modules["emotion"],
            "growth": self.modules["growth"],
            "body": self.modules["body"],
            "hobbies": self.modules["hobbies"],
            "proactive": self.modules["proactive"],
            "panel": self.modules["panel"],
        }
        self.store = Store(self.state_dir)
        self.plugin_store = Store(self.plugin_dir)

        # 主动私聊：配置只管开关/目标/模型/检查节奏；频率、安静时段等在
        # proactive.json 模板里（第六张可编辑表），改完保存即热生效。
        self.proactive_target_umo = str(self.cfg.get("proactive_target_umo") or "").strip()
        self.proactive_provider_id = str(self.cfg.get("proactive_provider_id") or "").strip()
        try:
            self.proactive_check_seconds = max(
                10, int(self.cfg.get("proactive_check_seconds") or 120))
        except (TypeError, ValueError):
            self.proactive_check_seconds = 120
        self._proactive_task = None
        self.proactive = proactive_service.ProactiveService(
            self.store,
            self.templates,
            enabled=self.enabled and self.modules["proactive"] and not self.external,
            target_umo=self.proactive_target_umo,
            modules=self.modules,
            profile=self.profile,
            send=self._proactive_send,
            llm=self._proactive_generate,
            persona_loader=self._proactive_persona,
            log=self._proactive_log,
        )

        # 内置记忆：自己的 SQLite，落在 plugin_data/memory，不碰 AstrBot 记忆库
        self.memory_core = None
        backend = str(self.cfg.get("memory_backend") or "core").strip().lower()
        demo = bool(self.cfg.get("demo_mode", True))
        self.binding = binding.describe(self.owner_ids, self.enabled and self.features['memory'],
                                        backend, source_mode == 'external', demo)
        self.owner_platform = str(self.cfg.get('owner_platform_id') or '').strip()
        if self.binding['status'] == 'bound' and not self.owner_platform:
            try:
                platforms = [p['id'] for p in context.get_config().get('platform', [])
                             if p.get('enable') and p.get('id')]
            except (AttributeError, TypeError, KeyError):
                platforms = []
            if len(platforms) == 1:
                self.owner_platform = str(platforms[0])
            else:
                self.binding.update(status='platform_required', source='none', owner_mask='')
        if self.binding['status'] == 'bound' and MemoryCore is not None:
            mem_dir = resolve_path(
                self.cfg.get("memory_dir"), "", self.plugin_dir / "memory", base=self.plugin_dir
            )
            try:
                directory = binding.owner_directory(mem_dir, self.owner_ids[0],
                    str(self.cfg.get('legacy_memory_owner_id') or '').strip(), platform=self.owner_platform)
                self.memory_core = MemoryCore(directory, demo=False)
            except Exception as exc:  # noqa: BLE001
                logger.warning("[companion] memory core failed: %s", exc)
                self.memory_core = None

        self.memory_hooks = None
        if self.memory_core is not None and MemoryHooks is not None:
            try:
                self.memory_hooks = MemoryHooks(
                    str(self.memory_core.db_path),
                    self.owner_ids[0],
                    {
                        "memory_enabled": bool(self.cfg.get("memory_enabled", True)),
                        "memory_budget_tokens": int(self.cfg.get("memory_budget_tokens") or 256),
                        "memory_min_score": float(self.cfg.get("memory_min_score") or 0.15),
                        "memory_semantic_min_score": float(
                            self.cfg.get("memory_semantic_min_score") or 0.70),
                        "memory_embedding_url": str(self.cfg.get("memory_embedding_url") or ""),
                        "memory_embedding_cache": str(self.cfg.get("memory_embedding_cache") or ""),
                        "memory_embedding_model": str(
                            self.cfg.get("memory_embedding_model") or "BAAI/bge-m3"),
                    },
                )
                logger.info("[companion] memory hooks ready")
            except Exception as exc:  # noqa: BLE001
                logger.warning("[companion] memory hooks failed: %s", exc)
                self.memory_hooks = None
        if self.binding['status'] == 'bound' and self.memory_hooks is None:
            self.binding.update(status='unavailable', source='none')

        if not self.external:
            seed(self.state_dir, demo=demo, profile=self.profile,
                 features=self.features, templates=self.templates, seed_memory=False)
        self.plugin_store.write("panel_profile.json", {
            "profile": self.profile,
            "features": self.features,
            "binding": self.binding,
            "bound_db": str(self.memory_core.db_path) if self.memory_hooks else None,
            "external_export": self.external,
        })
        if callable(getattr(context, 'register_web_api', None)):
            context.register_web_api('/' + PLUGIN_NAME + '/memory-binding', self.binding_status,
                                     ['GET'], 'Read masked memory binding status')
            context.register_web_api('/' + PLUGIN_NAME + '/templates', self.templates_get,
                                     ['GET'], 'Read persona templates')
            context.register_web_api('/' + PLUGIN_NAME + '/templates', self.templates_save,
                                     ['POST'], 'Validate and save persona templates (admin)')
            context.register_web_api('/' + PLUGIN_NAME + '/import-reality', self.import_reality,
                                     ['POST'], 'Parse a local calendar or place file into a template preview (admin)')

        if not self.enabled:
            logger.info("[companion] disabled by config")
            return
        if self.modules["panel"]:
            self._start_panel()
        else:
            logger.info("[companion] panel disabled by config")
        if not self.external:
            interval = max(10, int(self.cfg.get("heartbeat_seconds") or 60))
            self._thread, self._stop = heartbeat_start(
                self.store,
                interval=interval,
                templates=self.templates,
                modules=self.modules,
                on_error=lambda exc: logger.warning("[companion] heartbeat: %s", exc),
                lock=self._engine_lock,
            )
        logger.info(
            "[companion] mode=%s state=%s panel=http://%s:%s",
            "external" if self.external else "plugin",
            self.state_dir,
            PANEL_HOST,
            self.port,
        )
        if self.external and self.modules["proactive"]:
            logger.info("[companion] proactive disabled in external (read-only) mode")
        self._ensure_proactive_task()

    async def binding_status(self):
        public = dict(self.binding)
        if self.memory_hooks:
            try:
                public['last_write_at'], _ = binding.read_core(self.memory_core.db_path)
            except Exception:
                public.update(status='unavailable', source='none')
        port = self.port if self._panel and self._panel.poll() is None else None
        return {'status': 'ok', 'data': {'binding': public, 'panel_port': port}}

    def _templates_allowed(self):
        """Only the signed-in dashboard administrator may edit templates."""
        try:
            from astrbot.api.web import request as web_request

            dashboard = self.context.get_config().get("dashboard") or {}
            admin = str(dashboard.get("username") or "")
            return bool(admin and web_request.username == admin
                        and web_request.plugin_name == PLUGIN_NAME)
        except Exception:  # noqa: BLE001
            return False

    async def templates_get(self):
        if not self._templates_allowed():
            return {'status': 'error', 'message': '请使用管理员账号登录 AstrBot。'}
        try:
            pkg = Path(__file__).resolve().parent / "templates" / "persona"
            data = template_edit.snapshot(self.plugin_dir, pkg)
            data["dir"] = str(self.persona_dir)
            return {'status': 'ok', 'data': data}
        except Exception as exc:  # noqa: BLE001
            logger.warning("[companion] templates read failed: %s", exc)
            return {'status': 'error', 'message': f'读取模板失败：{exc}'}

    async def templates_save(self):
        if not self._templates_allowed():
            return {'status': 'error', 'message': '请使用管理员账号登录 AstrBot。'}
        self._ensure_proactive_task()
        from astrbot.api.web import request as web_request
        try:
            payload = await web_request.json()
        except Exception:  # noqa: BLE001
            return {'status': 'error', 'message': '需要 JSON 请求。'}
        if not isinstance(payload, dict) or payload.get("action") not in ("save", "reset"):
            return {'status': 'error', 'message': '无效的操作。'}
        name = payload.get("name")
        try:
            template_edit._safe_name(name)
            pkg = Path(__file__).resolve().parent / "templates" / "persona"
            with self._engine_lock:
                if payload["action"] == "save":
                    result = template_edit.apply(self.plugin_dir, pkg, edits={name: payload.get("data")})
                else:
                    result = template_edit.apply(self.plugin_dir, pkg, reset=[name])
                self._reload_templates()
        except template_edit.InvalidTemplate as exc:
            return {'status': 'error', 'message': str(exc)}
        except Exception as exc:  # noqa: BLE001
            logger.warning("[companion] templates save failed: %s", exc)
            return {'status': 'error', 'message': f'保存失败，原文件未替换：{exc}'}
        logger.info("[companion] persona template saved: %s", name)
        return {'status': 'ok', 'data': {**result, 'name': name}}

    async def import_reality(self):
        """Parse user-supplied ICS/GPX/KML/GeoJSON/CSV locally; never fetch a map service."""
        if not self._templates_allowed():
            return {'status': 'error', 'message': '请使用管理员账号登录 AstrBot。'}
        from astrbot.api.web import request as web_request
        try:
            payload = await web_request.json()
        except Exception:  # noqa: BLE001
            return {'status': 'error', 'message': '需要 JSON 请求。'}
        if not isinstance(payload, dict):
            return {'status': 'error', 'message': '无效的导入请求。'}
        text = payload.get("text")
        if not isinstance(text, str) or not text.strip():
            return {'status': 'error', 'message': '文件是空的。'}
        if len(text.encode("utf-8")) > 2 * 1024 * 1024:
            return {'status': 'error', 'message': '文件太大（上限 2 MB）。'}
        kind = str(payload.get("kind") or "auto").strip().lower()
        if kind == "auto":
            kind = "ics" if "BEGIN:VCALENDAR" in text.upper() else "places"
        if kind not in ("ics", "places"):
            return {'status': 'error', 'message': '请选择日历 ICS 或地点文件。'}
        date = str(payload.get("date") or "").strip()
        if date and not re.fullmatch(r"\d{4}-\d{2}-\d{2}", date):
            return {'status': 'error', 'message': '选定日期格式应为 YYYY-MM-DD。'}
        try:
            pkg = Path(__file__).resolve().parent / "templates" / "persona"
            with self._engine_lock:
                body = template_edit.snapshot(self.plugin_dir, pkg)["files"]["body"]["data"]
                if kind == "ics":
                    result = reality_import.import_calendar(body, text, date or None)
                else:
                    result = reality_import.import_places(body, text)
                template_edit.validate("body", result["body"])
        except (ValueError, template_edit.InvalidTemplate) as exc:
            return {'status': 'error', 'message': str(exc)}
        except Exception as exc:  # noqa: BLE001
            logger.warning("[companion] reality import failed: %s", exc)
            return {'status': 'error', 'message': f'解析失败：{exc}'}
        return {'status': 'ok', 'data': {'name': 'body', 'data': result["body"],
                                         'summary': result["summary"], 'warnings': result.get("warnings") or []}}

    def _reload_templates(self):
        """Hot-reload the effective templates without restarting the bot."""
        pkg = Path(__file__).resolve().parent / "templates" / "persona"
        user = self.plugin_dir / "persona"
        self.persona_dir = user if (user / "example.json").is_file() else pkg
        fresh = persona_templates.load(self.persona_dir)
        if fresh.get("_warnings"):
            raise template_edit.InvalidTemplate("；".join(fresh["_warnings"]))
        self.pronoun = persona_templates.pronoun(fresh)
        self.profile["her_name"] = persona_templates.resolve_name(self.cfg, fresh)
        self.profile["pronoun"] = self.pronoun
        fresh["_persona_name"] = self.profile["her_name"]
        # Keep the same dict object: the heartbeat thread holds this reference.
        self.templates.clear()
        self.templates.update(fresh)
        self.plugin_store.write("panel_profile.json", {
            "profile": self.profile,
            "features": self.features,
            "binding": self.binding,
            "bound_db": str(self.memory_core.db_path) if self.memory_hooks else None,
            "external_export": self.external,
        })
        if self.modules.get("panel") and self._panel is not None and self._panel.poll() is None:
            self._stop_panel()
            self._start_panel()

    # ------------------------------------------------------------ proactive
    def _ensure_proactive_task(self):
        """Start the proactive loop on the running event loop when possible.

        ``__init__`` may run outside an event loop (some tests / loaders), so
        the task is created lazily and also retried from async hooks.
        """
        if not self.enabled or self.external or not self.modules.get("proactive"):
            return
        task = getattr(self, "_proactive_task", None)
        if task is not None and not task.done():
            return
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return
        self._proactive_task = loop.create_task(self._proactive_loop())

    async def _proactive_loop(self):
        """Check on a timer; all gating, quota and failure reasons are in the service."""
        try:
            while not self._stop.is_set():
                await asyncio.sleep(self.proactive_check_seconds)
                if self._stop.is_set():
                    break
                try:
                    await self.proactive.beat()
                except asyncio.CancelledError:
                    raise
                except Exception as exc:  # noqa: BLE001 - the loop must survive a bad beat
                    logger.warning("[companion] proactive beat: %s", exc)
        except asyncio.CancelledError:
            pass

    def _proactive_log(self, level, text):
        """Route service logs through AstrBot's logger."""
        writer = getattr(logger, str(level), None) or logger.info
        try:
            writer(text)
        except Exception:  # noqa: BLE001
            pass

    async def _proactive_send(self, umo, text):
        """Send one plain-text private message through AstrBot's context."""
        from astrbot.api.event import MessageChain
        from astrbot.api.message_components import Plain

        sender = getattr(self.context, "send_message", None)
        if not callable(sender):
            raise RuntimeError("AstrBot context.send_message 不可用")
        result = await sender(umo, MessageChain([Plain(text=text)]))
        return result

    async def _resolve_chat_provider(self, umo):
        """Pick the configured provider, or AstrBot's provider for this session."""
        ctx = self.context
        provider_id = str(self.cfg.get("proactive_provider_id") or "").strip()
        if provider_id:
            provider = None
            getter = getattr(ctx, "get_provider_by_id", None)
            if callable(getter):
                provider = getter(provider_id)
                if inspect.isawaitable(provider):
                    provider = await provider
            if provider is None:
                manager = getattr(ctx, "provider_manager", None)
                manager_getter = getattr(manager, "get_provider_by_id", None)
                if callable(manager_getter):
                    provider = await manager_getter(provider_id)
            if provider is None:
                raise RuntimeError("找不到指定的模型提供商：%s" % provider_id)
            return provider
        getter_async = getattr(ctx, "get_using_provider_async", None)
        if callable(getter_async):
            provider = await getter_async(umo=umo)
            if provider is not None:
                return provider
        getter = getattr(ctx, "get_using_provider", None)
        if callable(getter):
            provider = getter(umo=umo)
            if inspect.isawaitable(provider):
                provider = await provider
            if provider is not None:
                return provider
        return None

    async def _proactive_generate(self, prompt, system_prompt, umo):
        """Ask AstrBot's chat provider for one short proactive message."""
        provider = await self._resolve_chat_provider(umo)
        if provider is None:
            raise RuntimeError("没有可用的对话模型（聊天 Provider）")
        response = await provider.text_chat(
            prompt=prompt, system_prompt=system_prompt, contexts=None)
        if isinstance(response, str):
            return response
        return str(getattr(response, "completion_text", "") or "")

    async def _proactive_persona(self, umo):
        """Read AstrBot's persona prompt for the target session, when available."""
        manager = getattr(self.context, "persona_manager", None)
        getter = getattr(manager, "get_default_persona_v3", None)
        if not callable(getter):
            return ""
        try:
            persona = getter(umo=umo)
            if inspect.isawaitable(persona):
                persona = await persona
        except Exception:  # noqa: BLE001 - persona is optional, never blocks sending
            return ""
        if isinstance(persona, dict):
            return str(persona.get("prompt") or "")
        return str(getattr(persona, "prompt", "") or "")

    def _record_owner_session(self, event):
        """Remember the UMO of the owner's latest private chat (auto target)."""
        try:
            umo = str(getattr(event, "unified_msg_origin", "") or "")
            return self.proactive.remember_owner_session(umo)
        except Exception as exc:  # noqa: BLE001 - recording the target must not block chat
            logger.warning("[companion] proactive target record: %s", exc)
            return False

    def _start_panel(self):
        panel = Path(__file__).resolve().parent / "panel" / "server.py"
        if not panel.is_file():
            logger.warning("[companion] panel/server.py missing")
            return
        port = _free_port(self.port)
        if port is None:
            logger.warning("[companion] no free port near %s", self.port)
            return
        self.port = port
        try:
            log_path = self.plugin_dir / "panel_logs" / "panel.out"
            log_path.parent.mkdir(parents=True, exist_ok=True)
            self._panel_log = log_path.open("a", encoding="utf-8")
            flags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
            env = os.environ.copy()
            env["PYTHONIOENCODING"] = "utf-8"
            self._panel = subprocess.Popen(
                [
                    sys.executable,
                    str(panel),
                    "--data-dir",
                    str(self.state_dir),
                    "--runtime-dir",
                    str(self.plugin_dir),
                    "--profile",
                    str(self.plugin_dir / "panel_profile.json"),
                    "--port",
                    str(self.port),
                ],
                cwd=str(Path(__file__).resolve().parent),
                stdout=self._panel_log,
                stderr=subprocess.STDOUT,
                env=env,
                creationflags=flags,
            )
            time.sleep(0.6)
            if self._panel.poll() is not None:
                logger.warning("[companion] panel exited immediately; see %s", log_path)
        except Exception as exc:  # noqa: BLE001
            logger.warning("[companion] panel start failed: %s", exc)
            self._panel = None

    def _stop_panel(self):
        panel = self._panel
        self._panel = None
        if panel is not None and panel.poll() is None:
            try:
                panel.terminate()
                panel.wait(timeout=4)
            except Exception:  # noqa: BLE001
                try:
                    panel.kill()
                except Exception:
                    pass
        if self._panel_log is not None:
            try:
                self._panel_log.close()
            except Exception:
                pass
            self._panel_log = None

    @filter.event_message_type(filter.EventMessageType.ALL, priority=999)
    async def on_message(self, event: AstrMessageEvent):
        """Update the portable state from owner chat; never blocks a reply."""
        if self.external or not self.enabled:
            return
        self._ensure_proactive_task()
        try:
            sender = event.get_sender_id() or ""
            if sender and sender == (event.get_self_id() or ""):
                return
            is_private = bool(event.is_private_chat())
            is_owner = bool(event.is_admin()) or (bool(sender) and sender in self.owner_ids)
            # 自动记主人最近一次私聊 UMO：即使 chat_events 关了也记，之后打开
            # proactive_enabled 就能直接找到目标；群聊、非主人不记。
            if is_private and is_owner:
                self._record_owner_session(event)
            if not self.chat_events:
                return
            if self.chat_private_only and not is_private:
                return
            if self.chat_owner_only and not is_owner:
                return
            text_value = (event.get_message_str() or "").strip()
            if not text_value or text_value.startswith("/"):
                return
            with self._engine_lock:
                engine_on_message(
                    self.store,
                    text_value,
                    is_owner=is_owner,
                    now=time.time(),
                    # 记忆由 hooks 统一写入，旧路径关掉避免双写
                    remember=False,
                    growth=self.chat_growth and self.modules["growth"],
                    modules=self.modules,
                    memory_interval=self.chat_memory_interval,
                    templates=self.templates,
                    memory_core=None,
                )
        except Exception as exc:  # noqa: BLE001
            logger.warning("[companion] chat bridge: %s", exc)

    @filter.on_llm_request()
    async def inject_state(self, event: AstrMessageEvent, req) -> None:
        """在回复前补一句角色此刻的状态；不改动已有 system_prompt 的其余内容。"""
        if not self.enabled:
            return
        self._ensure_proactive_task()
        try:
            if self.modules.get("state_inject", True):
                hint = inject.state_hint(self.store, self.modules, templates=self.templates)
                if hint:
                    inject.apply(req, hint)
            if self.modules.get("intimacy", False) and not self.external:
                is_owner = self._is_owner(event)
                is_private = bool(event.is_private_chat())
                text_now = event.get_message_str()
                # 真实更新入口：亲近会缓慢累积，明确撤回会清零
                intimacy_mod.observe(self.store, True, is_owner, is_private, text_now)
                tone = intimacy_mod.tone_hint(
                    self.store, True, is_owner, is_private, text_now
                )
                if tone:
                    inject.apply(req, tone)
            if self.memory_hooks is not None and event.get_platform_id() == self.owner_platform:
                # 记忆接口自己往 req 追加一段，只调用一次，勿再拼接
                await self.memory_hooks.recall(event, req)
        except Exception as exc:  # noqa: BLE001 - 注入失败不能挡住回复
            logger.warning("[companion] inject: %s", exc)

    def _is_owner(self, event) -> bool:
        """判断发送者是不是主人。

        Args:
            event: 消息事件。

        Returns:
            是主人则 True。
        """
        try:
            sender = str(event.get_sender_id())
        except Exception:  # noqa: BLE001
            return False
        if self.owner_ids:
            return sender in self.owner_ids
        # 没配 owner_ids：只信 AstrBot 自己的管理员判定，判不出来就当不是
        try:
            return bool(event.is_admin())
        except Exception:  # noqa: BLE001
            return False

    @filter.on_llm_response()
    async def remember_reply(self, event: AstrMessageEvent, resp) -> None:
        """回复完成后，从主人私聊里记一条陈述；群聊和非主人不写。"""
        if self.enabled:
            self._ensure_proactive_task()
        if self.memory_hooks is None or not self.chat_memory or not self.enabled:
            return
        try:
            if event.get_platform_id() == self.owner_platform:
                await self.memory_hooks.remember(event, resp)
        except Exception as exc:  # noqa: BLE001 - 记忆失败不能影响回复
            logger.warning("[companion] memory remember: %s", exc)

    @filter.command("面板")
    async def panel_cmd(self, event: AstrMessageEvent):
        if not self.enabled:
            return
        """查看予其真实面板地址（仅主人）。"""
        if not event.is_admin():
            yield event.plain_result("面板只给主人看。")
            return
        if not self.modules["panel"]:
            yield event.plain_result("面板已关闭（panel_enabled=false）；改配置后重启插件。")
            return
        if self._panel is None or self._panel.poll() is not None:
            yield event.plain_result("面板没起来；看 plugin_data 里的 panel_logs/panel.out。")
            return
        yield event.plain_result(
            "予其真实：http://%s:%s\n只监听本机；命令/记忆/模拟按配置显示。"
            % (PANEL_HOST, self.port)
        )

    @filter.command("状态")
    async def state_cmd(self, event: AstrMessageEvent):
        if not self.enabled:
            return
        """查看角色此刻的状态（仅主人）。"""
        if not event.is_admin():
            yield event.plain_result("这个只给主人看。")
            return
        state = self.store.read("rhythm/state.json", {}) or {}
        activity = state.get("activity") or {}
        mood = self.store.read("mood.json", {}) or {}
        disabled = [name for name, on in self.modules.items() if not on]
        yield event.plain_result(
            "%s此刻：%s\n心情：%s\n模式：%s\n模块：%s"
            % (
                self.pronoun,
                activity.get("label") or "——",
                round(float(mood.get("value") or 0.62) * 100),
                "外部只读" if self.external else "插件引擎",
                "全开" if not disabled else "关闭 " + "/".join(disabled),
            )
        )

    async def terminate(self):
        self._stop.set()
        task = getattr(self, "_proactive_task", None)
        self._proactive_task = None
        if task is not None and not task.done():
            task.cancel()
            try:
                await task
            except (asyncio.CancelledError, Exception):  # noqa: B014 - cancel is best effort
                pass
        if self._thread is not None:
            self._thread.join(timeout=3)
        self._stop_panel()
        logger.info("[companion] stopped")
