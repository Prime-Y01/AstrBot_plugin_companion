# -*- coding: utf-8 -*-
import json
import shutil
import sqlite3
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

from engine import relation
from engine.chat import on_message
from engine.memory import load_export
from engine.seed import seed
from engine.store import Store


class ChatTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="companion_chat_"))
        self.store = seed(self.tmp, demo=True)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_owner_message(self):
        before = self.store.read("mood.json")["value"]
        result = on_message(self.store, "今天第一次和你一起看了海，我很开心", now=time.time())
        self.assertTrue(result["positive"])
        self.assertGreater(self.store.read("mood.json")["value"], before)
        self.assertEqual(self.store.read("rhythm/state.json")["activity"]["id"], "chat_together")
        self.assertIn("和你说了一会儿话", self.store.read("her_life.json")["events"])
        self.assertEqual(len(load_export(self.store)["items"]), 31)
        self.assertTrue(result["growth"])
        con = sqlite3.connect(str(self.store.path("growth/growth.db")))
        try:
            count = con.execute("select count(*) from milestones where source='chat'").fetchone()[0]
        finally:
            con.close()
        self.assertEqual(count, 1)

    def test_only_explicit_character_or_shared_completions(self):
        for text in ("你第一次做完了蛋糕吗", "你第一次做好了蛋糕？", "希望你第一次做好了蛋糕",
                     "我第一次做好了蛋糕", "她第一次做好了蛋糕", "你的朋友第一次画完了一幅画",
                     "你第一次想做蛋糕", "你第一次做好了蛋糕的计划吗", "听说你第一次做好了蛋糕",
                     "我们第一次看海", "你第一次做好了蛋糕吧", "你第一次没做好蛋糕"):
            with self.subTest(text=text):
                self.assertIsNone(on_message(self.store, text, remember=False)["growth"])
        self.assertIsNone(on_message(self.store, "你第一次做好了蛋糕", modules={"growth": False})["growth"])
        self.assertTrue(on_message(self.store, "你第一次做好了蛋糕")["growth"])
        self.assertIsNone(on_message(self.store, "今天你第一次自己做好了蛋糕！")["growth"])

    def test_throttle(self):
        now = time.time()
        on_message(self.store, "第一句话在这里", now=now)
        on_message(self.store, "第二句话在这里", now=now + 10)
        self.assertEqual(len(load_export(self.store)["items"]), 31)

    def test_not_owner(self):
        before = len(load_export(self.store)["items"])
        on_message(self.store, "群友说的话", is_owner=False, now=time.time())
        self.assertEqual(len(load_export(self.store)["items"]), before)

    def _fresh(self):
        tmp = Path(tempfile.mkdtemp(prefix="companion_chat_rel_"))
        self.addCleanup(shutil.rmtree, tmp, True)
        return Store(tmp)

    def test_owner_message_fulfils_promise_before_due(self):
        store = self._fresh()
        now = datetime(2026, 12, 21, 9, 30).timestamp()
        first = on_message(store, "明天带你去吃面", now=now, remember=False, growth=False)
        self.assertTrue(first["relation"]["promise"])
        self.assertTrue(first["relation"]["promise_id"])
        due = relation.open_promises(store)[0]["due"]
        self.assertGreater(due, now)
        self.assertEqual("parsed", first["relation"]["due_source"])
        second = on_message(store, "我已经带你去吃面了", now=now + 60,
                            remember=False, growth=False)
        self.assertEqual(1, len(second["relation"]["done"]))
        self.assertEqual([], relation.open_promises(store))
        self.assertEqual([], second["broken"])
        # Deadline passes: done promise is never broken, no sulk, mood not dropped.
        mood_before = json.loads((store.path("mood.json")).read_text(encoding="utf-8"))["value"]
        later = on_message(store, "今天天气不错", now=due + 60, remember=False, growth=False)
        self.assertEqual([], later["broken"])
        self.assertFalse(relation.sulk_active(store))
        mood_after = json.loads((store.path("mood.json")).read_text(encoding="utf-8"))["value"]
        self.assertNotIn("broken", [p["status"] for p in json.loads(
            store.path("relation.json").read_text(encoding="utf-8"))["promises"]])
        emo_path = store.path("emotion/emotion.json")
        if emo_path.exists():
            emo = json.loads(emo_path.read_text(encoding="utf-8"))
            self.assertEqual(0, float((emo.get("e") or {}).get("委屈", {}).get("i") or 0))
        # Only the normal neutral mood nudge applies here, never a broken penalty.
        self.assertGreater(mood_after, mood_before - 0.0101)

    def test_owner_message_cancels_promise_without_breaking(self):
        store = self._fresh()
        now = datetime(2026, 12, 21, 9, 30).timestamp()
        on_message(store, "明天带你去吃面", now=now, remember=False, growth=False)
        due = relation.open_promises(store)[0]["due"]
        out = on_message(store, "算了，不去了", now=now + 60, remember=False, growth=False)
        self.assertEqual(1, len(out["relation"]["cancelled"]))
        self.assertEqual("cancelled", json.loads(
            store.path("relation.json").read_text(encoding="utf-8"))["promises"][0]["status"])
        later = on_message(store, "今天天气不错", now=due + 60, remember=False, growth=False)
        self.assertEqual([], later["broken"])
        self.assertFalse(relation.sulk_active(store))

    def test_owner_message_after_due_breaks_and_sulks(self):
        store = self._fresh()
        now = datetime(2026, 12, 21, 9, 30).timestamp()
        on_message(store, "明天带你去吃面", now=now, remember=False, growth=False)
        due = relation.open_promises(store)[0]["due"]
        before = json.loads(store.path("mood.json").read_text(encoding="utf-8"))["value"]
        out = on_message(store, "今天天气不错", now=due + 60, remember=False, growth=False)
        self.assertEqual(1, len(out["broken"]))
        self.assertEqual("sulk", out["sulk"])
        self.assertTrue(relation.sulk_active(store))
        self.assertLess(out["mood"], before)
        after = json.loads(store.path("mood.json").read_text(encoding="utf-8"))["value"]
        self.assertLess(after, before)
        # A late "done" cannot undo a promise that was already broken at its due.
        late = on_message(store, "我做到了", now=due + 120, remember=False, growth=False)
        self.assertEqual([], late["relation"]["done"])
        data = json.loads(store.path("relation.json").read_text(encoding="utf-8"))
        self.assertEqual("broken", data["promises"][0]["status"])


if __name__ == "__main__":
    unittest.main()
