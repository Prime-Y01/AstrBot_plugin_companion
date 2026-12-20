# -*- coding: utf-8 -*-
"""主动私聊服务：从真实状态挑由头 -> LLM 写一句 -> 经 AstrBot 真发送。

``engine/proactive.py`` 只负责「现在能不能发、发哪条由头」的纯判定；本模块把
它接到插件宿主上，并把发送前后的状态写回数据目录::

    proactive/owner_session.json   最近一次主人私聊的 UMO（自动记）
    proactive/runtime.json         最近一次检查、拦截、发送或失败的原因
    proactive/state.json           Proactive 的 pending/sent（额度与去重）

本模块不 import astrbot、不直接联网、不碰 QQ：``send`` / ``llm`` /
``persona_loader`` 由 ``main.py`` 注入，测试用 fake 协程替换即可。

候选只来自数据目录里的真实记录：

- ``loops``      ``hobbies.json`` 里已开工但没做完的项目（名称来自模板）；
- ``reminders``  ``relation.json`` 里还没完成、也还没到期的承诺；
- ``ambient``    ``rhythm/state.json`` 的当前活动 + ``now.json`` 的地点，
                  以及 6 小时内的 ``reality.json`` 天气记录；
- ``thread``     今天的 ``her_life.json`` 事件与 ``today_thread.json`` 条目。

任何候选都不够时 ``evaluate`` 返回 ``no_anchor``，不会调用 LLM，更不会发消息。
"""

from __future__ import annotations

import hashlib
import inspect
import re

from . import clock as _clock
from .proactive import Proactive
from .store import Store

OWNER_SESSION_PATH = "proactive/owner_session.json"
RUNTIME_PATH = "proactive/runtime.json"
FAILURE_BACKOFF_SECONDS = 15 * 60
LOG_REPEAT_SECONDS = 6 * 3600
MAX_MESSAGE_CHARS = 80
FRESH_WEATHER_SECONDS = 6 * 3600
RECENT_HOBBY_SECONDS = 48 * 3600

_SPACES = re.compile(r"\s+")
_LABELS = {
    "loops": "没做完的事",
    "reminders": "答应过但还没做完的事",
    "ambient": "此刻的真实状态",
    "thread": "今天真实发生过的小事",
}
_QUOTES = "\"'“”‘’`「」『』"
_LEADING_LABEL = re.compile(r"^(?:主动消息|私聊消息|消息|回复|正文)\s*[:：]\s*")


def _short_hash(text):
    """Return a short stable hex digest for dedupe keys.

    Args:
        text: Anchor text.

    Returns:
        First 12 hex characters of SHA-1 of *text*.
    """
    return hashlib.sha1(str(text or "").strip().encode("utf-8")).hexdigest()[:12]


def _day(stamp):
    """Return the local calendar day of *stamp* as ``YYYY-MM-DD``.

    Args:
        stamp: Epoch seconds.

    Returns:
        Local date string.
    """
    return _clock.strftime("%Y-%m-%d", stamp)


def _as_number(value, default=0.0):
    """Convert *value* to float, falling back to *default* when unusable.

    Args:
        value: Raw value.
        default: Fallback.

    Returns:
        Float or *default*.
    """
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def is_private_umo(value):
    """Check that a unified message origin points at a private chat.

    AstrBot's UMO format is ``platform_id:message_type:session_id`` (see
    ``MessageSession.from_str``); private chats use ``FriendMessage``.

    Args:
        value: Candidate UMO string.

    Returns:
        True only for a well-formed ``FriendMessage`` UMO.
    """
    parts = str(value or "").strip().split(":", 2)
    return (
        len(parts) == 3
        and all(part.strip() for part in parts)
        and parts[1] == "FriendMessage"
    )


def clean_reply(raw, name=""):
    """Normalize one LLM completion into a single short private message.

    Args:
        raw: Raw completion text.
        name: Character name; strips an accidental ``名字：`` speaker prefix.

    Returns:
        One line, at most :data:`MAX_MESSAGE_CHARS` characters; empty when the
        completion contains nothing usable.
    """
    lines = [line.strip() for line in str(raw or "").replace("\r", "\n").split("\n") if line.strip()]
    if not lines:
        return ""
    text = " ".join(lines)
    text = _SPACES.sub(" ", text).strip().strip(_QUOTES).strip()
    for _ in range(2):
        updated = _LEADING_LABEL.sub("", text)
        if name:
            updated = re.sub(
                r"^(?:%s|TA)\s*[:：]\s*" % re.escape(str(name)),
                "",
                updated,
            )
        updated = updated.strip().strip(_QUOTES).strip()
        if updated == text:
            break
        text = updated
    if not text:
        return ""
    if len(text) > MAX_MESSAGE_CHARS:
        text = text[:MAX_MESSAGE_CHARS].rstrip("，,；;、：: ")
    return text.strip()


class ProactiveService:
    """Send one proactive private message when real state offers a reason.

    The host injects every side effect. ``send(umo, text)`` and
    ``llm(prompt, system_prompt, umo)`` may be coroutine functions (the
    plugin's are); ``persona_loader(umo)`` is an optional coroutine returning
    the AstrBot persona prompt. ``log(level, text)`` receives throttled
    progress lines only — never the message body.
    """

    def __init__(
        self,
        store,
        templates,
        *,
        enabled=False,
        target_umo="",
        modules=None,
        profile=None,
        send=None,
        llm=None,
        persona_loader=None,
        log=None,
        failure_backoff_seconds=FAILURE_BACKOFF_SECONDS,
    ):
        """Bind the service to the plugin's state store and templates.

        Args:
            store: ``Store`` instance or a directory path.
            templates: Loaded persona templates (same dict the heartbeat uses,
                so a hot-reload in main is seen on the next beat).
            enabled: Master switch from plugin config (``proactive_enabled``);
                False is a hard off.
            target_umo: Optional manual target; empty means "use the UMO
                saved by :meth:`remember_owner_session`".
            modules: Module switches; when a source module is off its
                candidates are skipped.
            profile: Display profile mapping (her_name / owner_name).
            send: ``send(umo, text)`` coroutine/callable; returns truthy on
                delivery, False when AstrBot found no matching platform.
            llm: ``llm(prompt, system_prompt, umo)`` coroutine/callable that
                returns the completion text.
            persona_loader: Optional ``persona_loader(umo)`` returning the
                AstrBot persona prompt (may be async).
            log: ``log(level, text)`` callable; throttled by the service.
            failure_backoff_seconds: Pause after a generation/send failure so a
                broken provider cannot be retried on every beat.
        """
        self.store = store if hasattr(store, "read") and hasattr(store, "write") else Store(store)
        self.templates = templates if isinstance(templates, dict) else {}
        self.enabled = bool(enabled)
        self.target_umo = str(target_umo or "").strip()
        self.modules = modules if isinstance(modules, dict) else {}
        self.profile = profile if isinstance(profile, dict) else {}
        self._send = send
        self._llm = llm
        self.persona_loader = persona_loader
        self._log = log
        self.failure_backoff_seconds = max(1, int(failure_backoff_seconds or FAILURE_BACKOFF_SECONDS))
        self._log_key = ""
        self._log_at = 0.0
        self._last_status = {}

    # ------------------------------------------------------------------ state
    def _runtime(self):
        """Read ``proactive/runtime.json``; missing or broken means empty."""
        data = self.store.read(RUNTIME_PATH, {})
        return data if isinstance(data, dict) else {}

    def remember_owner_session(self, umo, now=None):
        """Save the owner's latest private-chat UMO for automatic targeting.

        Group chats and malformed UMOs are ignored so a saved target can never
        turn into a public message.

        Args:
            umo: ``event.unified_msg_origin`` / ``str(event.session)``.
            now: Epoch seconds; defaults to the active clock.

        Returns:
            True when the UMO was valid and saved, else False.
        """
        value = str(umo or "").strip()
        if not is_private_umo(value):
            return False
        stamp = _clock.time() if now is None else float(now)
        self.store.write(OWNER_SESSION_PATH, {"umo": value, "at": int(stamp)})
        return True

    def target(self):
        """Resolve the current target session.

        Returns:
            Tuple ``(umo, source)`` where source is ``manual``, ``auto`` or
            ``none``; *umo* is empty when there is no target.
        """
        if self.target_umo:
            return self.target_umo, "manual"
        saved = self.store.read(OWNER_SESSION_PATH, {})
        if isinstance(saved, dict):
            value = str(saved.get("umo") or "").strip()
            if value:
                return value, "auto"
        return "", "none"

    def _module_on(self, name):
        """Report whether a source module is enabled (missing key = on)."""
        value = self.modules.get(name, True) if isinstance(self.modules, dict) else True
        return bool(value)

    def _profile_name(self, key, default):
        value = self.profile.get(key) if isinstance(self.profile, dict) else ""
        return str(value or default).strip() or default

    # -------------------------------------------------------------- candidates
    def loops_candidates(self, now):
        """Unfinished projects that have already been started.

        Args:
            now: Epoch seconds.

        Returns:
            Candidate dicts for the engine's ``loops`` slot.
        """
        if not self._module_on("hobbies"):
            return []
        spec = self.templates.get("hobbies") or {}
        projects = spec.get("projects") if isinstance(spec, dict) else None
        data = self.store.read("hobbies.json", {}) or {}
        entries = data.get("projects") if isinstance(data, dict) else None
        if not isinstance(entries, dict) or not isinstance(projects, list):
            return []
        out = []
        for project in projects:
            if not isinstance(project, dict):
                continue
            pid = str(project.get("id") or project.get("name") or "").strip()
            if not pid:
                continue
            steps = project.get("steps") if isinstance(project.get("steps"), list) else []
            total = len(steps)
            entry = entries.get(pid)
            if not total or not isinstance(entry, dict):
                continue
            try:
                step = int(entry.get("step") or 0)
            except (TypeError, ValueError):
                step = 0
            if step <= 0 or step >= total:
                continue  # 还没开工的不算「没做完」；做完了的也不再提
            name = str(project.get("name") or pid).strip() or pid
            last_at = _as_number(entry.get("last_at"), 0.0)
            if last_at and 0 <= now - last_at <= RECENT_HOBBY_SECONDS:
                score = 0.72
                tail = "，最近还在做"
            elif last_at and 0 <= now - last_at <= 7 * 86400:
                score = 0.64
                tail = ""
            else:
                score = 0.58
                tail = ""
            out.append(
                {
                    "text": "我手上的长期项目「%s」已经做到第 %d/%d 步，还没做完%s。"
                    % (name, step, total, tail),
                    "reason": "hobby:%s:step%d" % (pid, step),
                    "reason_type": "loops",
                    "score": score,
                    "topic": "hobby:%s" % pid,
                }
            )
        return out

    def reminders_candidates(self, now):
        """Promises that are still open and not past their due time.

        Args:
            now: Epoch seconds.

        Returns:
            Candidate dicts for the engine's ``reminders`` slot.
        """
        if not self._module_on("relation"):
            return []
        data = self.store.read("relation.json", {}) or {}
        promises = data.get("promises") if isinstance(data, dict) else None
        if not isinstance(promises, list):
            return []
        out = []
        for item in promises:
            if not isinstance(item, dict) or item.get("done"):
                continue
            text = str(item.get("text") or "").strip()
            if not text:
                continue
            due = _as_number(item.get("due"), 0.0)
            created = _as_number(item.get("created"), 0.0)
            if not due or due <= now:
                continue  # 过期由 relation 模块判失约，不再当作可提醒的约定
            when = _clock.strftime("%m-%d %H:%M", due)
            score = 0.86 if due - now <= 12 * 3600 else 0.72
            out.append(
                {
                    "text": "我答应过一件事还没做完：「%s」，约定时间 %s。" % (text[:80], when),
                    "reason": "promise:%s:%d" % (_short_hash(text), int(created)),
                    "reason_type": "reminders",
                    "score": score,
                    "topic": "promise:%s" % _short_hash(text),
                }
            )
        return out

    def ambient_candidates(self, now):
        """The current activity / place and a fresh weather record if any.

        Args:
            now: Epoch seconds.

        Returns:
            Candidate dicts for the engine's ``ambient`` slot.
        """
        out = []
        state = self.store.read("rhythm/state.json", {}) or {}
        activity = state.get("activity") if isinstance(state, dict) else None
        if isinstance(activity, dict):
            aid = str(activity.get("id") or "").strip()
            label = str(activity.get("label") or "").strip()
            if aid and label:
                now_data = self.store.read("now.json", {}) or {}
                place = now_data.get("place") if isinstance(now_data, dict) else {}
                room = now_data.get("room") if isinstance(now_data, dict) else {}
                place = place if isinstance(place, dict) else {}
                room = room if isinstance(room, dict) else {}
                where = str(room.get("name") or place.get("name") or "").strip()
                if place.get("kind") == "home":
                    where = str(room.get("name") or where).strip()
                started = _as_number(activity.get("started"), 0.0)
                updated = _as_number(state.get("updated_at"), 0.0)
                score = 0.6 if updated and 0 <= now - updated <= 1800 else 0.58
                fact = "我现在%s，正在%s。" % (("在" + where) if where else "", label)
                out.append(
                    {
                        "text": fact,
                        "reason": "activity:%s:%s:%d" % (_day(now), aid, int(started)),
                        "reason_type": "ambient",
                        "score": score,
                        "topic": "activity:%s" % aid,
                    }
                )
        reality = self.store.read("reality.json", {}) or {}
        weather = reality.get("weather") if isinstance(reality, dict) else None
        if isinstance(weather, dict):
            wtext = str(weather.get("text") or "").strip()
            updated_at = _as_number(reality.get("updated_at"), 0.0)
            if wtext and updated_at and 0 <= now - updated_at <= FRESH_WEATHER_SECONDS:
                age = now - updated_at
                score = 0.6 if age <= 2 * 3600 else 0.56
                out.append(
                    {
                        "text": "我这边的天气记录是：%s。" % wtext[:40],
                        "reason": "weather:%s:%s:%d" % (_day(now), wtext[:20], int(updated_at)),
                        "reason_type": "ambient",
                        "score": score,
                        "topic": "weather",
                    }
                )
        return out

    def thread_candidates(self, now):
        """Concrete things recorded today (life events / today thread).

        Args:
            now: Epoch seconds.

        Returns:
            Candidate dicts for the engine's ``thread`` slot.
        """
        day = _day(now)
        out = []
        seen = set()

        def add(text, kind):
            value = str(text or "").strip()
            if not value or value in seen:
                return
            seen.add(value)
            out.append(
                {
                    "text": "今天真实发生过的一件小事：%s。" % value[:100],
                    "reason": "today:%s:%s:%s" % (kind, day, _short_hash(value)),
                    "reason_type": "thread",
                    "score": 0.68,
                    "topic": "today:%s" % _short_hash(value),
                }
            )

        thread_data = self.store.read("today_thread.json", {}) or {}
        if isinstance(thread_data, dict) and str(thread_data.get("day") or "") == day:
            for item in thread_data.get("items") or []:
                if isinstance(item, dict):
                    add(item.get("text"), "thread")
        life = self.store.read("her_life.json", {}) or {}
        if isinstance(life, dict) and str(life.get("date") or "") == day:
            for event in life.get("events") or []:
                add(event, "life")
            discovery = str(life.get("discovery") or "").strip()
            if discovery:
                add(discovery, "discovery")
        return out[:8]

    def _disturb_reason(self):
        """Reasons not to start a private chat right now.

        Returns:
            ``sulking`` / ``with_owner`` / ``resting`` or an empty string.
        """
        if self._module_on("relation"):
            relation = self.store.read("relation.json", {}) or {}
            sulk = relation.get("sulk") if isinstance(relation, dict) else None
            rounds = _as_number(sulk.get("rounds"), 0.0) if isinstance(sulk, dict) else 0.0
            if rounds > 0:
                return "sulking"
        state = self.store.read("rhythm/state.json", {}) or {}
        if isinstance(state, dict):
            activity = state.get("activity") if isinstance(state.get("activity"), dict) else {}
            if state.get("with_owner") or activity.get("with_owner"):
                return "with_owner"
            if activity.get("deep"):
                return "resting"
        return ""

    # ----------------------------------------------------------------- prompts
    async def _system_prompt(self, umo):
        """Build the instructions for the message-writing LLM call."""
        her = self._profile_name("her_name", "TA")
        owner = self._profile_name("owner_name", "你")
        base = (
            "你是%s。现在你要主动给%s发一条私聊消息。\n"
            "要求：只输出要发送的正文，一句口语化的短消息，不超过%d个字；"
            "不要加引号、前缀、解释、动作描写，不要分成多条。\n"
            "只能依据下面给出的真实情况来写：不要编造未提供的聊天内容、约定、天气、行程或共同经历；"
            "情况里没写的细节就不要说。"
            % (her, owner, MAX_MESSAGE_CHARS)
        )
        persona = ""
        if callable(self.persona_loader):
            try:
                persona = self.persona_loader(umo)
                if inspect.isawaitable(persona):
                    persona = await persona
            except Exception:  # noqa: BLE001 - persona is optional, never blocks sending
                persona = ""
        persona = str(persona or "").strip()[:4000]
        if persona:
            base = "【角色人格设定】\n%s\n\n【本次任务】\n%s" % (persona, base)
        return base

    def _user_prompt(self, hit, stamp):
        """Build the user prompt carrying the real-state anchor."""
        reason_type = str(hit.get("reason_type") or "")
        owner = self._profile_name("owner_name", "你")
        when = _clock.strftime("%Y-%m-%d %H:%M", stamp)
        label = _LABELS.get(reason_type, reason_type or "由头")
        return (
            "现在时间：%s\n由头类型：%s\n真实情况：%s\n"
            "请据此写一句现在主动发给%s的话。" % (when, label, hit.get("text") or "", owner)
        )

    # ------------------------------------------------------------------ output
    def _write_log(self, key, level, text, stamp):
        """Emit *text* at most once per key per LOG_REPEAT_SECONDS."""
        if not callable(self._log):
            return
        if key == self._log_key and 0 <= stamp - self._log_at < LOG_REPEAT_SECONDS:
            return
        self._log_key = key
        self._log_at = stamp
        try:
            self._log(level, text)
        except Exception:  # noqa: BLE001 - logging must never break a beat
            pass

    def _blocked(self, reason, stamp, detail=""):
        """Record a skipped beat in runtime.json and log it (throttled)."""
        runtime = self._runtime()
        runtime["last_check_at"] = int(stamp)
        runtime["last_action"] = "blocked"
        runtime["last_blocked"] = reason
        runtime["last_blocked_at"] = int(stamp)
        if detail:
            runtime["last_blocked_detail"] = str(detail)[:200]
        self.store.write(RUNTIME_PATH, runtime)
        tail = (" (%s)" % detail) if detail else ""
        self._write_log(
            "blocked:" + reason,
            "info",
            "[proactive] blocked: %s%s" % (reason, tail),
            stamp,
        )
        status = {"action": "blocked", "reason": reason, "at": int(stamp)}
        if detail:
            status["detail"] = detail
        self._last_status = status
        return status

    def _failed(self, reason, stamp, detail):
        """Record a failed generation/send and start the failure backoff."""
        runtime = self._runtime()
        runtime["last_check_at"] = int(stamp)
        runtime["last_action"] = "failed"
        runtime["last_blocked"] = reason
        runtime["last_blocked_at"] = int(stamp)
        runtime["last_error"] = str(detail)[:300]
        runtime["last_error_at"] = int(stamp)
        runtime["retry_after"] = int(stamp + self.failure_backoff_seconds)
        runtime["failure_count"] = int(_as_number(runtime.get("failure_count"), 0.0)) + 1
        self.store.write(RUNTIME_PATH, runtime)
        self._write_log(
            "failed:" + reason,
            "warning",
            "[proactive] failed: %s: %s" % (reason, str(detail)[:200]),
            stamp,
        )
        status = {"action": "failed", "reason": reason, "detail": str(detail)[:300], "at": int(stamp)}
        self._last_status = status
        return status

    async def _call(self, func, *args):
        """Call *func* and await it when it is awaitable."""
        result = func(*args)
        if inspect.isawaitable(result):
            result = await result
        return result

    async def beat(self, now=None):
        """Run one proactive check: gates -> anchor -> LLM -> send -> commit.

        Args:
            now: Epoch seconds; defaults to the active clock.

        Returns:
            Status dict: ``{"action": "sent", "reason_type", "reason", "text",
            "umo", "target_source", "at"}`` on delivery, or
            ``{"action": "blocked"|"failed", "reason", ...}`` otherwise.
        """
        stamp = _clock.time() if now is None else float(now)
        if not self.enabled:
            return self._blocked("disabled", stamp)
        umo, source = self.target()
        if not umo:
            return self._blocked("no_target", stamp)
        if not is_private_umo(umo):
            return self._blocked("invalid_target", stamp, "target must be a FriendMessage UMO")

        runtime = self._runtime()
        retry_after = _as_number(runtime.get("retry_after"), 0.0)
        if retry_after > stamp:
            return self._blocked("failure_backoff", stamp)

        disturb = self._disturb_reason()

        def empty_provider(_now):
            return []

        if disturb:
            providers = (empty_provider, empty_provider, empty_provider, empty_provider)
        else:
            providers = (
                self.loops_candidates,
                self.reminders_candidates,
                self.ambient_candidates,
                self.thread_candidates,
            )
        decider = Proactive.from_templates(
            self.templates,
            store=self.store,
            loops_provider=providers[0],
            reminders_provider=providers[1],
            ambient_provider=providers[2],
            thread_provider=providers[3],
        )
        hit = decider.evaluate(now=stamp)
        if hit is None:
            reason = decider.last_blocked or "no_anchor"
            if disturb and reason == "no_anchor":
                reason = disturb
            return self._blocked(reason, stamp)

        reason_type = str(hit.get("reason_type") or "")
        reason = str(hit.get("reason") or "")
        if not callable(self._llm):
            return self._failed("llm_failed", stamp, "no LLM callback configured")
        try:
            system_prompt = await self._system_prompt(umo)
            prompt = self._user_prompt(hit, stamp)
            raw = await self._call(self._llm, prompt, system_prompt, umo)
            text = clean_reply(raw, self._profile_name("her_name", ""))
        except Exception as exc:  # noqa: BLE001 - a broken model must not crash the loop
            return self._failed("llm_failed", stamp, "%s: %s" % (type(exc).__name__, exc))
        if not text:
            return self._failed("empty_reply", stamp, "LLM returned an empty or unusable reply")
        if not callable(self._send):
            return self._failed("send_failed", stamp, "no send callback configured")
        try:
            delivered = await self._call(self._send, umo, text)
        except Exception as exc:  # noqa: BLE001 - network/platform errors are reported, not raised
            return self._failed("send_failed", stamp, "%s: %s" % (type(exc).__name__, exc))
        if delivered is False:
            return self._failed("send_failed", stamp, "context.send_message returned False")

        decider.mark_sent(now=stamp)
        runtime = self._runtime()
        runtime.update(
            {
                "last_check_at": int(stamp),
                "last_action": "sent",
                "last_blocked": "",
                "last_blocked_at": 0,
                "last_sent_at": int(stamp),
                "last_sent_type": reason_type,
                "last_sent_reason": reason[:120],
                "last_sent_source": source,
                "last_error": "",
                "retry_after": 0,
                "failure_count": 0,
            }
        )
        self.store.write(RUNTIME_PATH, runtime)
        self._write_log(
            "sent:%s:%s" % (reason_type, _short_hash(reason)),
            "info",
            "[proactive] sent (%s): %s" % (reason_type, reason[:80]),
            stamp,
        )
        status = {
            "action": "sent",
            "reason_type": reason_type,
            "reason": reason,
            "text": text,
            "umo": umo,
            "target_source": source,
            "at": int(stamp),
        }
        self._last_status = status
        return status
