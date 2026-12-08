# -*- coding: utf-8 -*-
import json
import shutil
import tempfile
import time
import unittest
from pathlib import Path

from engine.proactive import Proactive
from engine.store import Store


def at(hour=12, minute=0):
    """A fixed local clock time today (keeps tests independent of run time)."""
    lt = time.localtime()
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, hour, minute, 0, 0, 0, -1))


class ProactiveTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="companion_proactive_"))
        self.store = Store(self.tmp)
        self.noon = at(12)
        self.night = at(2)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_no_provider_returns_none(self):
        decider = Proactive(self.store)
        self.assertIsNone(decider.evaluate(now=self.noon))
        self.assertEqual(decider.last_blocked, "no_anchor")
        self.assertFalse((self.tmp / "proactive" / "state.json").exists())

    def test_one_anchor_then_daily_cap(self):
        decider = Proactive(
            self.store,
            loops_provider=lambda now: {"reason": "画画没画完", "text": "那幅画我还没画完。"},
        )
        hit = decider.evaluate(now=self.noon)
        self.assertEqual(
            hit,
            {"reason_type": "loops", "reason": "画画没画完", "text": "那幅画我还没画完。"},
        )
        # 判定成功只记 pending，还没真发出去，不扣额度
        state = json.loads((self.tmp / "proactive" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(len(state["pending"]), 1)
        self.assertFalse(state.get("sent"))
        # 宿主真发出之后 mark_sent 才扣
        self.assertTrue(decider.mark_sent(now=self.noon + 30))
        self.assertIsNone(decider.evaluate(now=self.noon + 60))
        self.assertEqual(decider.last_blocked, "daily_cap")
        state = json.loads((self.tmp / "proactive" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(len(state["sent"]), 1)
        self.assertFalse(state.get("pending"))

    def test_decides_but_never_sends(self):
        decider = Proactive(self.store, thread_provider=lambda now: "今天看了一集动画")
        hit = decider.evaluate(now=self.noon)
        self.assertEqual(hit["reason_type"], "thread")
        self.assertEqual(hit["text"], "今天看了一集动画")
        # 只留判定状态，没有 outbox、没有别的发送痕迹
        names = sorted(item.name for item in (self.tmp / "proactive").iterdir())
        self.assertEqual(names, ["state.json"])
        self.assertFalse((self.tmp / "outbox.jsonl").exists())
        state = json.loads((self.tmp / "proactive" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(len(state["pending"]), 1)
        self.assertNotIn("sent", state)

    def test_same_reason_deduped_24h(self):
        def provider(now):
            return {"reason": "到点喝水", "text": "该喝水了。"}

        first = Proactive(self.store, reminders_provider=provider, daily_cap=5)
        self.assertIsNotNone(first.evaluate(now=self.noon))
        self.assertIsNone(first.evaluate(now=self.noon + 600))
        self.assertEqual(first.last_blocked, "no_anchor")
        later = Proactive(self.store, reminders_provider=provider, daily_cap=5)
        self.assertIsNotNone(later.evaluate(now=self.noon + 86400 + 1))

    def test_quiet_window(self):
        def provider(now):
            return {"reason": "已经挺晚了", "text": "还不睡？"}

        quiet = Proactive(self.store, ambient_provider=provider)
        self.assertIsNone(quiet.evaluate(now=self.night))
        self.assertEqual(quiet.last_blocked, "quiet")
        loud = Proactive(self.store, ambient_provider=provider, quiet=None)
        self.assertIsNotNone(loud.evaluate(now=self.night))

    def test_disabled_by_flag_or_config(self):
        def provider(now):
            return "外面下雨，带伞了吗？"

        off = Proactive(self.store, ambient_provider=provider, enabled=False)
        self.assertIsNone(off.evaluate(now=self.noon))
        self.assertEqual(off.last_blocked, "disabled")
        self.store.write("proactive/config.json", {"enabled": False})
        decider = Proactive(self.store, ambient_provider=provider)
        self.assertIsNone(decider.evaluate(now=self.noon))
        self.assertEqual(decider.last_blocked, "disabled")

    def test_priority_and_fallthrough(self):
        decider = Proactive(
            self.store,
            loops_provider=lambda now: {"reason": "先看这个", "text": "第一类"},
            reminders_provider=lambda now: {"reason": "再看这个", "text": "第二类"},
            daily_cap=2,
        )
        first = decider.evaluate(now=self.noon)
        second = decider.evaluate(now=self.noon + 60)
        third = decider.evaluate(now=self.noon + 120)
        self.assertEqual(first["reason_type"], "loops")
        # 第一类的由头今天用过了，往后找第二类
        self.assertEqual(second["reason_type"], "reminders")
        # 两类都进了 pending（都没真发，所以不扣额度），没有新由头
        self.assertIsNone(third)
        self.assertEqual(decider.last_blocked, "no_anchor")

    def test_provider_shapes_and_errors(self):
        def boom(now):
            raise RuntimeError("boom")

        def listing(now):
            return ["   ", {"reason": "备选一", "text": "备选一"}]

        decider = Proactive(self.store, loops_provider=boom, ambient_provider=listing)
        hit = decider.evaluate(now=self.noon)
        self.assertEqual(hit["reason_type"], "ambient")
        self.assertEqual(hit["reason"], "备选一")
        self.assertEqual(hit["text"], "备选一")

    def test_config_can_raise_cap(self):
        self.store.write("proactive/config.json", {"daily_cap": 2})
        counter = {"n": 0}

        def provider(now):
            counter["n"] += 1
            return {"reason": "第%d次" % counter["n"], "text": "第%d条" % counter["n"]}

        decider = Proactive(self.store, thread_provider=provider)
        self.assertIsNotNone(decider.evaluate(now=self.noon))
        self.assertTrue(decider.mark_sent(now=self.noon + 30))
        self.assertIsNotNone(decider.evaluate(now=self.noon + 60))
        self.assertTrue(decider.mark_sent(now=self.noon + 90))
        self.assertIsNone(decider.evaluate(now=self.noon + 120))
        self.assertEqual(decider.last_blocked, "daily_cap")

    def test_hard_off_ignores_config(self):
        self.store.write("proactive/config.json", {"enabled": True, "daily_cap": 5})
        decider = Proactive(
            self.store,
            thread_provider=lambda now: "配置也开不了",
            enabled=False,
        )
        self.assertIsNone(decider.evaluate(now=self.noon))
        self.assertEqual(decider.last_blocked, "disabled")

    def test_quota_spent_only_after_mark_sent(self):
        counter = {"n": 0}

        def provider(now):
            counter["n"] += 1
            return {"reason": "第%d次" % counter["n"], "text": "第%d条" % counter["n"]}

        decider = Proactive(self.store, thread_provider=provider)  # daily_cap=1
        first = decider.evaluate(now=self.noon)
        self.assertIsNotNone(first)
        # 没调 mark_sent：额度没扣，换一个由头还能判出来
        second = decider.evaluate(now=self.noon + 60)
        self.assertIsNotNone(second)
        self.assertNotEqual(first["reason"], second["reason"])
        state = json.loads((self.tmp / "proactive" / "state.json").read_text(encoding="utf-8"))
        self.assertFalse(state.get("sent"))
        self.assertEqual(len(state["pending"]), 2)
        # 真发一条：mark_sent 后额度才扣
        self.assertTrue(decider.mark_sent(now=self.noon + 120))
        self.assertIsNone(decider.evaluate(now=self.noon + 180))
        self.assertEqual(decider.last_blocked, "daily_cap")
        state = json.loads((self.tmp / "proactive" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual(len(state["sent"]), 1)
        self.assertEqual(len(state["pending"]), 1)
        # 没有 pending 可提交时 mark_sent 是空操作，也不建状态文件
        empty = Proactive(self.tmp / "empty")
        self.assertFalse(empty.mark_sent(now=self.noon + 240))
        self.assertFalse((self.tmp / "empty" / "proactive" / "state.json").exists())

    def test_pending_dedupes_same_reason_without_sending(self):
        decider = Proactive(
            self.store,
            thread_provider=lambda now: {"reason": "同一件事", "text": "同一句话"},
            daily_cap=5,
        )
        self.assertIsNotNone(decider.evaluate(now=self.noon))
        # 同一个由头 24h 内不重复返回；无新由头
        self.assertIsNone(decider.evaluate(now=self.noon + 60))
        self.assertEqual(decider.last_blocked, "no_anchor")

    def test_paths_must_stay_inside_store(self):
        bad_paths = (
            "../state.json",
            "..\\state.json",
            "proactive/../../state.json",
            str(self.tmp / "absolute.json"),
            "/tmp/absolute.json",
            "C" + ":\\absolute.json",
        )
        for bad in bad_paths:
            with self.assertRaises(ValueError):
                Proactive(self.store, state_path=bad)
            with self.assertRaises(ValueError):
                Proactive(self.store, config_path=bad)
        # 正常的子目录相对路径仍可用
        decider = Proactive(self.store, state_path="nested/state.json")
        self.assertEqual(decider.state_path, "nested/state.json")

    def test_accepts_plain_directory(self):
        plain = self.tmp / "plain"
        decider = Proactive(plain, thread_provider=lambda now: "走路径")
        self.assertIsNotNone(decider.evaluate(now=self.noon))
        self.assertTrue((plain / "proactive" / "state.json").is_file())


if __name__ == "__main__":
    unittest.main()
