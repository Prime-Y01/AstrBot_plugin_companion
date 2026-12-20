# -*- coding: utf-8 -*-
"""Proactive service: real-state anchors -> fake LLM -> fake send, never QQ."""

from __future__ import annotations

import asyncio
import json
import shutil
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path

from engine import template as persona_templates
from engine.proactive_service import (
    MAX_MESSAGE_CHARS,
    ProactiveService,
    clean_reply,
    is_private_umo,
)
from engine.store import Store

ROOT = Path(__file__).resolve().parents[1]
PKG = ROOT / "templates" / "persona"
UMO = "aiocqhttp:FriendMessage:10001"
GROUP_UMO = "aiocqhttp:GroupMessage:20002"


def local_at(hour=12, minute=0, day_offset=0):
    """Local timestamp on a fixed hour/minute relative to today."""
    base = datetime.now().replace(hour=hour, minute=minute, second=0, microsecond=0)
    return (base + timedelta(days=day_offset)).timestamp()


def day_of(stamp):
    return datetime.fromtimestamp(stamp).strftime("%Y-%m-%d")


class FakeHost:
    """Fake AstrBot boundary: an async send and an async chat provider."""

    def __init__(self, reply="今天画画的时候想起你啦", send_result=True):
        self.reply = reply
        self.send_result = send_result
        self.sent = []
        self.prompts = []
        self.logs = []
        self.persona = ""
        self.llm_error = None
        self.send_error = None

    async def llm(self, prompt, system_prompt, umo):
        self.prompts.append((prompt, system_prompt, umo))
        if self.llm_error is not None:
            raise self.llm_error
        return self.reply

    async def send(self, umo, text):
        self.sent.append((umo, text))
        if self.send_error is not None:
            raise self.send_error
        return self.send_result

    async def persona_loader(self, umo):
        return self.persona

    def log(self, level, text):
        self.logs.append((level, text))


class ProactiveServiceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.store = Store(self.dir)
        self.templates = persona_templates.load(PKG)
        self.fake = FakeHost()
        self.noon = local_at(12, 0)

    def tearDown(self):
        self.tmp.cleanup()

    def _service(self, enabled=True, target_umo="", **kwargs):
        return ProactiveService(
            self.store,
            self.templates,
            enabled=enabled,
            target_umo=target_umo,
            profile={"her_name": "小满", "owner_name": "你"},
            send=kwargs.pop("send", self.fake.send),
            llm=kwargs.pop("llm", self.fake.llm),
            persona_loader=kwargs.pop("persona_loader", self.fake.persona_loader),
            log=kwargs.pop("log", self.fake.log),
            **kwargs,
        )

    def _seed_today(self, *events):
        self.store.write(
            "her_life.json",
            {"date": day_of(self.noon), "events": list(events), "discovery": ""},
        )

    def _seed_hobby(self, elapsed_hours=1.0):
        self.store.write(
            "hobbies.json",
            {
                "projects": {
                    "drawing": {
                        "step": 1,
                        "minutes": 5.0,
                        "last_at": int(self.noon - elapsed_hours * 3600),
                        "days": [day_of(self.noon)],
                    }
                }
            },
        )

    def _seed_promise(self, text="明天带你去吃面", hours_left=2.0):
        self.store.write(
            "relation.json",
            {
                "promises": [
                    {
                        "text": text,
                        "created": int(self.noon - 3600),
                        "due": int(self.noon + hours_left * 3600),
                        "done": False,
                    }
                ],
                "broken": [],
                "sulk": {"rounds": 0, "since": 0, "cause": ""},
            },
        )

    def _seed_activity(self, aid="draw", label="画画", started=100, **extra):
        self.store.write(
            "rhythm/state.json",
            {
                "activity": {
                    "id": aid,
                    "label": label,
                    "started": started,
                    "expected_end": int(self.noon + 3600),
                    "with_owner": extra.pop("with_owner", False),
                    "deep": extra.pop("deep", False),
                },
                "with_owner": extra.pop("state_with_owner", False),
                "updated_at": int(self.noon),
                **extra,
            },
        )
        self.store.write(
            "now.json",
            {
                "place": {"id": "home", "name": "家", "kind": "home"},
                "room": {"id": "study", "name": "书房"},
                "updated_at": int(self.noon),
            },
        )

    # ------------------------------------------------------------- pure helpers
    def test_private_umo_validation(self):
        self.assertTrue(is_private_umo(UMO))
        self.assertFalse(is_private_umo(GROUP_UMO))
        self.assertFalse(is_private_umo(""))
        self.assertFalse(is_private_umo("aiocqhttp:FriendMessage:"))
        self.assertFalse(is_private_umo("aiocqhttp:FriendMessage"))
        # split(":", 2) keeps the third part whole, so a session id containing ':' is still valid
        self.assertTrue(is_private_umo("aiocqhttp:FriendMessage:x:y"))

    def test_clean_reply(self):
        self.assertEqual("今天风有点凉", clean_reply("  “今天风有点凉”\n"))
        self.assertEqual("在吗", clean_reply("小满：在吗", "小满"))
        self.assertEqual("想你了", clean_reply("主动消息：想你了"))
        self.assertEqual("", clean_reply("\n  \n"))
        long_text = "啊" * 200
        self.assertEqual(MAX_MESSAGE_CHARS, len(clean_reply(long_text)))

    # ------------------------------------------------------------------ gating
    def test_no_target_and_bad_target_never_call_llm_or_send(self):
        self._seed_today("给绿萝换了水")
        svc = self._service()
        status = asyncio.run(svc.beat(now=self.noon))
        self.assertEqual({"action": "blocked", "reason": "no_target", "at": int(self.noon)}, status)
        self.assertEqual([], self.fake.prompts)
        self.assertEqual([], self.fake.sent)
        # repeated blocks are recorded but logged only once
        for _ in range(5):
            asyncio.run(svc.beat(now=self.noon))
        self.assertEqual(1, len(self.fake.logs))
        runtime = self.store.read("proactive/runtime.json")
        self.assertEqual("no_target", runtime["last_blocked"])
        self.assertEqual("blocked", runtime["last_action"])
        # a group UMO is never accepted or remembered
        self.assertFalse(svc.remember_owner_session(GROUP_UMO, now=self.noon))
        self.assertFalse(self.store.exists("proactive/owner_session.json"))
        # manual non-private targets are refused rather than sent to a group
        svc2 = self._service(target_umo=GROUP_UMO)
        status = asyncio.run(svc2.beat(now=self.noon))
        self.assertEqual("invalid_target", status["reason"])
        self.assertEqual([], self.fake.prompts)
        self.assertEqual([], self.fake.sent)

    def test_disabled_master_switch_records_reason_without_llm(self):
        self._seed_today("给绿萝换了水")
        svc = self._service(enabled=False, target_umo=UMO)
        for _ in range(4):
            status = asyncio.run(svc.beat(now=self.noon))
        self.assertEqual("disabled", status["reason"])
        self.assertEqual([], self.fake.prompts)
        self.assertEqual([], self.fake.sent)
        self.assertEqual(1, len(self.fake.logs))
        self.assertEqual("disabled", self.store.read("proactive/runtime.json")["last_blocked"])

    def test_template_enabled_false_is_also_a_hard_gate(self):
        self._seed_today("给绿萝换了水")
        self.templates["proactive"]["enabled"] = False
        svc = self._service(target_umo=UMO)
        status = asyncio.run(svc.beat(now=self.noon))
        self.assertEqual("disabled", status["reason"])
        self.assertEqual([], self.fake.prompts)
        self.assertEqual([], self.fake.sent)

    def test_quiet_hours_block_and_empty_list_disables_them(self):
        self._seed_today("给绿萝换了水")
        night = local_at(23, 45)
        svc = self._service(target_umo=UMO)
        status = asyncio.run(svc.beat(now=night))
        self.assertEqual("quiet", status["reason"])
        self.assertEqual([], self.fake.prompts)
        self.assertEqual([], self.fake.sent)
        self.assertEqual("quiet", self.store.read("proactive/runtime.json")["last_blocked"])
        # [] in the template explicitly turns the quiet window off
        self.templates["proactive"]["quiet_hours"] = []
        status = asyncio.run(svc.beat(now=night))
        self.assertEqual("sent", status["action"])
        self.assertEqual(1, len(self.fake.sent))

    def test_daily_cap_zero_stops_everything(self):
        self._seed_today("给绿萝换了水")
        self.templates["proactive"]["daily_cap"] = 0
        svc = self._service(target_umo=UMO)
        status = asyncio.run(svc.beat(now=self.noon))
        self.assertEqual("daily_cap", status["reason"])
        self.assertEqual([], self.fake.prompts)

    # --------------------------------------------------------- real candidates
    def test_empty_or_stale_state_has_no_anchor(self):
        svc = self._service(target_umo=UMO)
        status = asyncio.run(svc.beat(now=self.noon))
        self.assertEqual("no_anchor", status["reason"])
        self.assertEqual([], self.fake.prompts)
        self.assertEqual([], self.fake.sent)
        self.assertFalse(self.store.exists("proactive/state.json"))
        # yesterday's life events and a stale weather record are not "today"
        self.store.write(
            "her_life.json",
            {"date": day_of(self.noon - 86400), "events": ["昨天的事"], "discovery": ""},
        )
        self.store.write(
            "reality.json",
            {"weather": {"text": "晴 22°C"}, "updated_at": int(self.noon - 7 * 3600)},
        )
        status = asyncio.run(svc.beat(now=self.noon))
        self.assertEqual("no_anchor", status["reason"])
        self.assertEqual([], self.fake.prompts)

    def test_today_thread_anchor_is_sent_through_fake_send_and_spends_quota(self):
        self._seed_today("把窗打开了一点，风是凉的")
        self.assertTrue(self._service().remember_owner_session(UMO, now=self.noon))
        self.fake.persona = "说话短，有点倔。"
        self.fake.reply = "今天风有点凉"
        svc = self._service()  # no manual target: uses the saved UMO
        status = asyncio.run(svc.beat(now=self.noon))
        self.assertEqual("sent", status["action"])
        self.assertEqual("thread", status["reason_type"])
        self.assertEqual("auto", status["target_source"])
        self.assertEqual(UMO, status["umo"])
        self.assertEqual("今天风有点凉", status["text"])
        self.assertEqual([(UMO, "今天风有点凉")], self.fake.sent)
        # the LLM saw the real state and persona, not invented facts
        prompt, system_prompt, umo = self.fake.prompts[0]
        self.assertEqual(UMO, umo)
        self.assertIn("把窗打开了一点，风是凉的", prompt)
        self.assertIn("不要编造", system_prompt)
        self.assertIn("说话短，有点倔。", system_prompt)
        self.assertIn("小满", system_prompt)
        state = self.store.read("proactive/state.json")
        self.assertEqual(1, len(state["sent"]))
        self.assertFalse(state.get("pending"))
        runtime = self.store.read("proactive/runtime.json")
        self.assertEqual("sent", runtime["last_action"])
        self.assertEqual("thread", runtime["last_sent_type"])
        self.assertEqual(int(self.noon), runtime["last_sent_at"])
        # a fresh service instance still finds the saved UMO without any event
        again = self._service()
        self.assertEqual((UMO, "auto"), again.target())
        status = asyncio.run(again.beat(now=self.noon + 60))
        self.assertEqual("daily_cap", status["reason"])
        self.assertEqual(1, len(self.fake.sent))

    def test_unfinished_hobby_project_is_a_loops_anchor(self):
        self._seed_hobby(elapsed_hours=1.0)
        self.fake.reply = "那幅画还差两步，我慢慢画。"
        svc = self._service(target_umo=UMO)
        status = asyncio.run(svc.beat(now=self.noon))
        self.assertEqual("sent", status["action"])
        self.assertEqual("loops", status["reason_type"])
        self.assertEqual("hobby:drawing:step1", status["reason"])
        prompt = self.fake.prompts[0][0]
        self.assertIn("画一幅画", prompt)
        self.assertIn("1/3", prompt)
        # a fresh project with no progress at all is not "unfinished"
        self.store.write("hobbies.json", {"projects": {"drawing": {"step": 0, "minutes": 0}}})
        self.store.write("proactive/state.json", {})
        self.store.write("proactive/runtime.json", {})
        status = asyncio.run(svc.beat(now=self.noon + 60))
        self.assertEqual("no_anchor", status["reason"])

    def test_open_promise_is_a_reminders_anchor_but_due_past_is_not(self):
        self._seed_promise(hours_left=2.0)
        svc = self._service(target_umo=UMO)
        status = asyncio.run(svc.beat(now=self.noon))
        self.assertEqual("sent", status["action"])
        self.assertEqual("reminders", status["reason_type"])
        self.assertIn("明天带你去吃面", self.fake.prompts[0][0])
        # move the clock past the due time: no reminder is generated for it
        self.store.write("proactive/state.json", {})
        self.store.write("proactive/runtime.json", {})
        self.store.write(
            "relation.json",
            {
                "promises": [
                    {"text": "过期的事", "created": int(self.noon - 7200),
                     "due": int(self.noon - 60), "done": False}
                ],
                "broken": [],
                "sulk": {"rounds": 0, "since": 0, "cause": ""},
            },
        )
        status = asyncio.run(svc.beat(now=self.noon))
        self.assertEqual("no_anchor", status["reason"])

    def test_ambient_activity_and_weather_are_real_state(self):
        self._seed_activity()
        self.fake.reply = "我在书房画画，窗外挺好的。"
        svc = self._service(target_umo=UMO)
        status = asyncio.run(svc.beat(now=self.noon))
        self.assertEqual("sent", status["action"])
        self.assertEqual("ambient", status["reason_type"])
        prompt = self.fake.prompts[0][0]
        self.assertIn("书房", prompt)
        self.assertIn("画画", prompt)
        # fresh weather is a candidate after the activity is used and cap allows
        self.templates["proactive"]["daily_cap"] = 5
        self.store.write(
            "reality.json",
            {"weather": {"text": "小雨 12°C"}, "updated_at": int(self.noon - 600)},
        )
        status = asyncio.run(svc.beat(now=self.noon + 60))
        self.assertEqual("sent", status["action"])
        self.assertEqual("ambient", status["reason_type"])
        self.assertIn("小雨 12°C", self.fake.prompts[-1][0])

    def test_with_owner_sulking_and_deep_rest_do_not_disturb(self):
        self._seed_today("给绿萝换了水")
        svc = self._service(target_umo=UMO)
        self._seed_activity(with_owner=True)
        self.assertEqual("with_owner", asyncio.run(svc.beat(now=self.noon))["reason"])
        self._seed_activity(deep=True)
        self.assertEqual("resting", asyncio.run(svc.beat(now=self.noon))["reason"])
        self._seed_activity()
        self.store.write(
            "relation.json",
            {"promises": [], "broken": [],
             "sulk": {"rounds": 1, "since": int(self.noon), "cause": "失约"}},
        )
        self.assertEqual("sulking", asyncio.run(svc.beat(now=self.noon))["reason"])
        self.assertEqual([], self.fake.prompts)
        self.assertEqual([], self.fake.sent)

    # -------------------------------------------------------- scores and limits
    def test_min_score_filters_weak_candidates(self):
        self._seed_today("给绿萝换了水")
        self.templates["proactive"]["min_score"] = 0.9
        svc = self._service(target_umo=UMO)
        status = asyncio.run(svc.beat(now=self.noon))
        self.assertEqual("no_anchor", status["reason"])
        self.assertEqual([], self.fake.prompts)
        self.templates["proactive"]["min_score"] = 0.5
        status = asyncio.run(svc.beat(now=self.noon))
        self.assertEqual("sent", status["action"])

    def test_same_topic_hours_from_template_blocks_repeat_topic(self):
        self.templates["proactive"].update(
            {"daily_cap": 5, "quiet_hours": [], "same_topic_hours": 24, "min_score": 0})
        self._seed_activity(started=100)
        svc = self._service(target_umo=UMO)
        self.assertEqual("sent", asyncio.run(svc.beat(now=self.noon))["action"])
        # same activity id starts again (new reason) inside the same topic window
        self._seed_activity(started=200)
        status = asyncio.run(svc.beat(now=self.noon + 60))
        self.assertEqual("no_anchor", status["reason"])
        self.assertEqual(1, len(self.fake.sent))
        # 0 turns the topic window off: the new occurrence is allowed
        self.templates["proactive"]["same_topic_hours"] = 0
        status = asyncio.run(svc.beat(now=self.noon + 120))
        self.assertEqual("sent", status["action"])
        self.assertEqual(2, len(self.fake.sent))

    def test_daily_cap_two_allows_two_then_stops(self):
        self._seed_today("给绿萝换了水", "翻了两页没看完的书")
        self.templates["proactive"]["daily_cap"] = 2
        svc = self._service(target_umo=UMO)
        self.assertEqual("sent", asyncio.run(svc.beat(now=self.noon))["action"])
        self.assertEqual("sent", asyncio.run(svc.beat(now=self.noon + 60))["action"])
        self.assertEqual("daily_cap", asyncio.run(svc.beat(now=self.noon + 120))["reason"])
        self.assertEqual(2, len(self.fake.sent))

    # --------------------------------------------------------------- failures
    def test_llm_failure_records_reason_backs_off_and_does_not_spend_quota(self):
        self._seed_today("给绿萝换了水")
        self.fake.llm_error = RuntimeError("provider down")
        svc = self._service(target_umo=UMO)
        status = asyncio.run(svc.beat(now=self.noon))
        self.assertEqual("failed", status["action"])
        self.assertEqual("llm_failed", status["reason"])
        self.assertEqual([], self.fake.sent)
        runtime = self.store.read("proactive/runtime.json")
        self.assertEqual("llm_failed", runtime["last_blocked"])
        self.assertIn("provider down", runtime["last_error"])
        self.assertEqual(int(self.noon + 900), runtime["retry_after"])
        state = self.store.read("proactive/state.json")
        self.assertTrue(state.get("pending"))
        self.assertFalse(state.get("sent"))
        # within backoff: no LLM call, no log spam
        for offset in (60, 120, 300):
            status = asyncio.run(svc.beat(now=self.noon + offset))
            self.assertEqual("failure_backoff", status["reason"])
        self.assertEqual(1, len(self.fake.prompts))
        # one log for the failure itself, one for the first backoff notice, not per beat
        self.assertEqual(2, len(self.fake.logs))

    def test_send_failure_records_reason_and_after_backoff_next_anchor_can_go(self):
        self._seed_today("给绿萝换了水", "翻了两页没看完的书")
        self.fake.send_result = False
        svc = self._service(target_umo=UMO)
        status = asyncio.run(svc.beat(now=self.noon))
        self.assertEqual("failed", status["action"])
        self.assertEqual("send_failed", status["reason"])
        self.assertIn("False", status["detail"])
        self.assertEqual(1, len(self.fake.sent))
        state = self.store.read("proactive/state.json")
        self.assertEqual(len(state["pending"]), 1)
        self.assertFalse(state.get("sent"))
        runtime = self.store.read("proactive/runtime.json")
        self.assertEqual("send_failed", runtime["last_blocked"])
        self.assertEqual(1, runtime["failure_count"])
        # network recovers: after 15 min the failed anchor stays pending (no resend),
        # the other today's item can be generated and sent.
        self.fake.send_result = True
        status = asyncio.run(svc.beat(now=self.noon + 901))
        self.assertEqual("sent", status["action"])
        self.assertIn("翻了两页没看完的书", self.fake.prompts[-1][0])
        self.assertEqual(2, len(self.fake.sent))
        state = self.store.read("proactive/state.json")
        self.assertEqual(len(state["sent"]), 1)
        self.assertEqual(0, self.store.read("proactive/runtime.json")["failure_count"])

    def test_send_exception_and_empty_reply_are_recorded_not_raised(self):
        self._seed_today("给绿萝换了水")
        self.fake.send_error = ConnectionError("offline")
        svc = self._service(target_umo=UMO)
        status = asyncio.run(svc.beat(now=self.noon))
        self.assertEqual("send_failed", status["reason"])
        self.assertIn("offline", status["detail"])
        self.assertFalse(self.store.read("proactive/state.json").get("sent"))
        # empty / unusable completion is a failure, never an empty message
        self.store.write("proactive/state.json", {})
        self.store.write("proactive/runtime.json", {})
        self.fake.send_error = None
        self.fake.reply = "  \n “” "
        status = asyncio.run(svc.beat(now=self.noon))
        self.assertEqual("empty_reply", status["reason"])
        # the failed send attempt did not add another sent message
        self.assertEqual(1, len(self.fake.sent))

    def test_recorded_blocked_reasons_are_persisted(self):
        svc = self._service(target_umo=UMO)
        asyncio.run(svc.beat(now=self.noon))
        self.assertEqual("no_anchor", self.store.read("proactive/runtime.json")["last_blocked"])
        self._seed_today("给绿萝换了水")
        self.templates["proactive"]["quiet_hours"] = ["00:00", "23:59"]
        asyncio.run(svc.beat(now=self.noon))
        self.assertEqual("quiet", self.store.read("proactive/runtime.json")["last_blocked"])
        self.assertEqual([], self.fake.prompts)
        self.assertEqual([], self.fake.sent)

    def test_panel_status_reads_runtime_and_template(self):
        from panel import server as panel_server

        self._seed_today("给绿萝换了水")
        self._seed_activity()
        svc = self._service(target_umo=UMO)
        svc.remember_owner_session(UMO, now=self.noon)
        self.assertEqual("sent", asyncio.run(svc.beat(now=self.noon))["action"])
        old_data, old_root = panel_server.DATA, panel_server.ROOT
        try:
            panel_server.DATA = self.dir
            panel_server.ROOT = ROOT
            info = panel_server.build_proactive(now=self.noon + 60)
        finally:
            panel_server.DATA, panel_server.ROOT = old_data, old_root
        self.assertTrue(info["built_in"])
        self.assertTrue(info["running"])
        self.assertEqual("sent", info["last_action"])
        self.assertEqual(1, info["sent_24h"])
        self.assertEqual(1, info["settings"]["daily_cap"])
        self.assertTrue(info["target_saved"])
        self.assertEqual([], [key for key in info if "umo" in key])  # no raw UMO in panel payload


if __name__ == "__main__":
    unittest.main()
