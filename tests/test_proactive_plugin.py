# -*- coding: utf-8 -*-
"""Plugin wiring for proactive private messages, using a fake AstrBot context.

No real QQ, no real AstrBot, no network: ``astrbot`` is replaced in
``sys.modules`` by small fakes and the provider/send are recorded.
"""

from __future__ import annotations

import asyncio
import importlib
import json
import sys
import tempfile
import threading
import types
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
UMO = "aiocqhttp:FriendMessage:10001"
GROUP_UMO = "aiocqhttp:GroupMessage:20002"


def local_at(hour=12, minute=0):
    base = datetime.now().replace(hour=hour, minute=minute, second=0, microsecond=0)
    return base.timestamp()


def day_of(stamp):
    return datetime.fromtimestamp(stamp).strftime("%Y-%m-%d")


class FakeResponse:
    def __init__(self, text):
        self.completion_text = text


class FakeProvider:
    def __init__(self, reply="今天风有点凉。"):
        self.reply = reply
        self.calls = []

    async def text_chat(self, prompt=None, system_prompt=None, contexts=None, **kwargs):
        self.calls.append({"prompt": prompt, "system_prompt": system_prompt, "umo": kwargs.get("umo")})
        return FakeResponse(self.reply)


class FakeContext:
    def __init__(self, provider=None):
        self.provider = provider
        self.sent = []
        self.provider_queries = []
        self.send_result = True
        self.routes = {}
        self.persona_prompt = "口吻提示：短句，有点倔。"
        self.persona_manager = types.SimpleNamespace(get_default_persona_v3=self._persona)
        self.provider_manager = types.SimpleNamespace(get_provider_by_id=self._provider_by_id)
        self._by_id = {}

    async def _persona(self, umo=None):
        return {"prompt": self.persona_prompt}

    async def _provider_by_id(self, provider_id):
        return self._by_id.get(provider_id)

    def get_provider_by_id(self, provider_id):
        return self._by_id.get(provider_id)

    def register_web_api(self, route, handler, methods, desc):
        self.routes[(route, tuple(methods))] = handler

    def get_config(self):
        return {"dashboard": {"username": "admin"}}

    async def get_using_provider_async(self, umo=None):
        self.provider_queries.append(umo)
        return self.provider

    async def send_message(self, session, chain):
        self.sent.append((session, chain))
        return self.send_result


class FakeEvent:
    def __init__(self, sender="10001", private=True, admin=True, text="早呀", umo=UMO):
        self.sender = sender
        self.private = private
        self.admin = admin
        self.text = text
        self.unified_msg_origin = umo

    def get_sender_id(self):
        return self.sender

    def get_self_id(self):
        return "bot"

    def is_private_chat(self):
        return self.private

    def is_admin(self):
        return self.admin

    def get_message_str(self):
        return self.text


class ProactivePluginTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.data_dir = Path(self.tmp.name) / "plugin_data"
        self.provider = FakeProvider()
        self.context = FakeContext(self.provider)

        fake_api = types.ModuleType("astrbot.api")
        fake_api.logger = types.SimpleNamespace(
            info=lambda *a, **k: None, warning=lambda *a, **k: None,
            error=lambda *a, **k: None, debug=lambda *a, **k: None)

        events = types.ModuleType("astrbot.api.event")

        def decorator(*args, **kwargs):
            return lambda fn: fn

        events.filter = types.SimpleNamespace(
            EventMessageType=types.SimpleNamespace(ALL=0),
            event_message_type=decorator, on_llm_request=decorator,
            on_llm_response=decorator, command=decorator)
        events.AstrMessageEvent = object

        class Plain:
            def __init__(self, text="", **kwargs):
                self.text = text

        class MessageChain:
            def __init__(self, chain=None):
                self.chain = list(chain or [])

        events.MessageChain = MessageChain
        components = types.ModuleType("astrbot.api.message_components")
        components.Plain = Plain

        stars = types.ModuleType("astrbot.api.star")
        stars.Context = object
        stars.Star = type("Star", (), {"__init__": lambda self, context: setattr(self, "context", context)})
        self.stars = stars
        stars.StarTools = types.SimpleNamespace(get_data_dir=lambda _: str(self.data_dir))
        web = types.ModuleType("astrbot.api.web")
        web.request = types.SimpleNamespace()
        fake_top = types.ModuleType("astrbot")
        fake_top.api = fake_api

        sysmods = {
            "astrbot": fake_top,
            "astrbot.api": fake_api,
            "astrbot.api.event": events,
            "astrbot.api.star": stars,
            "astrbot.api.message_components": components,
            "astrbot.api.web": web,
        }
        self._patch = patch.dict(sys.modules, sysmods)
        self._patch.start()
        self.addCleanup(self._patch.stop)
        self._paths = patch.object(sys, "path", [str(ROOT.parent), *sys.path])
        self._paths.start()
        self.addCleanup(self._paths.stop)
        sys.modules.pop("astrbot_plugin_companion.main", None)
        self.plugin = importlib.import_module("astrbot_plugin_companion.main")
        self.Chain = MessageChain
        # the real heartbeat thread is not needed here
        self.plugin.heartbeat_start = lambda *a, **k: (None, threading.Event())

    def tearDown(self):
        sys.modules.pop("astrbot_plugin_companion.main", None)

    def _make_app(self, **overrides):
        self.stars.StarTools.get_data_dir = lambda _: str(self.data_dir)
        cfg = dict(
            enabled=True,
            memory_enabled=False,
            demo_mode=False,
            panel_enabled=False,
            proactive_enabled=True,
            proactive_check_seconds=600,
        )
        cfg.update(overrides)
        return self.plugin.CompanionPlugin(self.context, cfg)

    def test_owner_private_message_records_umo_for_automatic_target(self):
        app = self._make_app()
        self.assertTrue(app.modules["proactive"])
        self.assertTrue(app.proactive.enabled)
        asyncio.run(app.on_message(FakeEvent(umo=UMO)))
        saved = app.store.read("proactive/owner_session.json")
        self.assertEqual(UMO, saved["umo"])
        # group / non-owner private messages never overwrite the target
        asyncio.run(app.on_message(FakeEvent(umo=GROUP_UMO, private=False, admin=True, text="群里说话")))
        asyncio.run(app.on_message(FakeEvent(sender="99999", admin=False, umo="aiocqhttp:FriendMessage:99999")))
        self.assertEqual(UMO, app.store.read("proactive/owner_session.json")["umo"])
        self.assertEqual((UMO, "auto"), app.proactive.target())
        asyncio.run(app.terminate())

    def test_beat_without_event_context_uses_saved_umo_and_real_send(self):
        app = self._make_app()
        noon = local_at(12, 0)
        app.store.write(
            "her_life.json",
            {"date": day_of(noon), "events": ["把窗打开了一点，风是凉的"], "discovery": ""},
        )
        # pretend the owner chatted earlier (the UMO was saved then)
        self.assertTrue(app.proactive.remember_owner_session(UMO, now=noon - 3600))
        asyncio.run(app.on_message(FakeEvent(text="/面板")))  # event exists but does not need to be reused
        # after chatting, the heartbeat would move on from "chat_together"; in
        # this sync test do the equivalent so we are not "with_owner" anymore
        app.store.write(
            "rhythm/state.json",
            {"activity": {"id": "idle", "label": "", "with_owner": False, "deep": False},
             "with_owner": False, "updated_at": int(noon)},
        )
        # service beat is called directly: no event object is passed or needed
        status = asyncio.run(app.proactive.beat(now=noon))
        self.assertEqual("sent", status["action"], status)
        self.assertEqual("auto", status["target_source"])
        self.assertEqual(UMO, status["umo"])
        # context.send_message received a real MessageChain with one Plain text component
        self.assertEqual(1, len(self.context.sent))
        session, chain = self.context.sent[0]
        self.assertEqual(UMO, session)
        self.assertEqual(1, len(chain.chain))
        self.assertEqual("今天风有点凉。", chain.chain[0].text)
        # provider received the real state fact, persona prompt and constraints
        self.assertEqual(1, len(self.provider.calls))
        call = self.provider.calls[0]
        self.assertIn("把窗打开了一点，风是凉的", call["prompt"])
        self.assertIn("不要编造", call["system_prompt"])
        self.assertIn("口吻提示：短句，有点倔。", call["system_prompt"])
        self.assertEqual([UMO], self.context.provider_queries)
        state = app.store.read("proactive/state.json")
        self.assertEqual(1, len(state["sent"]))
        runtime = app.store.read("proactive/runtime.json")
        self.assertEqual("sent", runtime["last_action"])
        # quota is now spent: another beat does not call the provider or send again
        second = asyncio.run(app.proactive.beat(now=noon + 60))
        self.assertEqual("daily_cap", second["reason"])
        self.assertEqual(1, len(self.provider.calls))
        self.assertEqual(1, len(self.context.sent))
        asyncio.run(app.terminate())

    def test_manual_target_and_provider_id_from_config_are_used(self):
        manual = "aiocqhttp:FriendMessage:77777"
        provider = FakeProvider("手动目标收到啦。")
        self.context.provider = None
        self.context._by_id["my-provider"] = provider
        app = self._make_app(proactive_target_umo=manual, proactive_provider_id="my-provider")
        noon = local_at(12, 0)
        app.store.write(
            "her_life.json",
            {"date": day_of(noon), "events": ["给绿萝换了水"], "discovery": ""},
        )
        asyncio.run(app.on_message(FakeEvent(umo=UMO)))  # auto UMO is recorded but manual wins
        self.assertEqual((manual, "manual"), app.proactive.target())
        app.store.write(
            "rhythm/state.json",
            {"activity": {"id": "idle", "label": "", "with_owner": False, "deep": False},
             "with_owner": False, "updated_at": int(noon)},
        )
        status = asyncio.run(app.proactive.beat(now=noon))
        self.assertEqual("sent", status["action"], status)
        self.assertEqual("manual", status["target_source"])
        self.assertEqual(manual, self.context.sent[0][0])
        self.assertEqual([], self.context.provider_queries)  # not the session default
        self.assertEqual(1, len(provider.calls))
        self.assertIn("给绿萝换了水", provider.calls[0]["prompt"])
        asyncio.run(app.terminate())

    def test_disabled_by_default_and_external_mode_does_not_send(self):
        app = self._make_app(proactive_enabled=False)
        self.assertFalse(app.modules["proactive"])
        self.assertFalse(app.proactive.enabled)
        self.assertIsNone(app._proactive_task)
        status = asyncio.run(app.proactive.beat(now=local_at(12, 0)))
        self.assertEqual("disabled", status["reason"])
        asyncio.run(app.terminate())

        external_dir = Path(self.tmp.name) / "external_state"
        external_dir.mkdir(parents=True, exist_ok=True)
        app2 = self._make_app(source_mode="external", external_data_dir=str(external_dir))
        self.assertFalse(app2.proactive.enabled)
        self.assertIsNone(app2._proactive_task)
        self.assertEqual("disabled", asyncio.run(app2.proactive.beat(now=local_at(12, 0)))["reason"])
        asyncio.run(app2.terminate())

    def test_check_seconds_clamped_and_loop_is_cancelled_on_terminate(self):
        async def scenario():
            app = self._make_app(proactive_check_seconds=1)
            self.assertEqual(10, app.proactive_check_seconds)
            task = app._proactive_task
            self.assertIsNotNone(task)
            await asyncio.sleep(0)
            await app.terminate()
            self.assertTrue(task.done())

        asyncio.run(scenario())

    def test_schema_and_template_page_document_real_fields(self):
        schema = json.loads((ROOT / "_conf_schema.json").read_text(encoding="utf-8"))
        for key in ("proactive_enabled", "proactive_target_umo",
                    "proactive_provider_id", "proactive_check_seconds"):
            self.assertIn(key, schema)
            self.assertTrue(schema[key]["description"].strip())
            self.assertTrue(schema[key]["hint"].strip())
        self.assertEqual(False, schema["proactive_enabled"]["default"])
        page = (ROOT / "views" / "templates" / "index.html").read_text(encoding="utf-8")
        self.assertIn("proactive", page)
        self.assertIn("主动私聊", page)
        self.assertIn('"daily_cap"', page)
        self.assertIn('"quiet_hours"', page)
        self.assertIn('"min_score"', page)
        self.assertIn('"same_topic_hours"', page)
        self.assertIn("六张", page)
        packaged = json.loads((ROOT / "templates" / "persona" / "proactive.json").read_text(encoding="utf-8"))
        self.assertTrue(packaged["enabled"])
        self.assertEqual(1, packaged["daily_cap"])


if __name__ == "__main__":
    unittest.main()
