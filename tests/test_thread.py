# -*- coding: utf-8 -*-
import contextlib
import json
import os
import shutil
import tempfile
import time
import unittest
from datetime import datetime
from pathlib import Path

from engine import clock
from engine.store import Store
from engine.thread import TodayThread


def at(hour=9, minute=0):
    """A fixed local clock time today (keeps tests independent of run time)."""
    lt = time.localtime()
    return time.mktime((lt.tm_year, lt.tm_mon, lt.tm_mday, hour, minute, 0, 0, 0, -1))


def stamp_at(year, month, day, hour, minute):
    """Local epoch seconds for an explicit date (cross-midnight tests)."""
    return datetime(year, month, day, hour, minute).timestamp()


@contextlib.contextmanager
def frozen(stamp):
    """Freeze ``engine.clock`` at ``stamp`` for the duration of the block."""
    saved = os.environ.get("DSH_NOW")
    clock.set_now(stamp)
    try:
        yield
    finally:
        if saved is None:
            clock.clear()
        else:
            clock.set_now(saved)


class ThreadTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="companion_thread_"))
        self.store = Store(self.tmp)
        self.thread = TodayThread(self.store)
        self.now = at(9)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_add_and_recent(self):
        self.assertTrue(self.thread.add("event", "做了饭", src="demo", at=self.now))
        self.assertTrue(self.thread.add("talk", "聊了买衣服", src="chat", at=self.now + 60))
        self.assertFalse(self.thread.add("event", "   ", at=self.now + 90))

        rows = self.thread.recent(5, now=self.now + 120)
        self.assertEqual([row["text"] for row in rows], ["聊了买衣服", "做了饭"])
        self.assertEqual(rows[0]["kind"], "talk")
        self.assertEqual(rows[0]["src"], "chat")
        self.assertEqual(rows[1]["src"], "demo")
        self.assertEqual(self.thread.recent(0, now=self.now + 120), [])

    def test_state_file_lives_under_given_dir(self):
        self.thread.add("thought", "想画画", at=self.now)
        path = self.tmp / "today_thread.json"
        self.assertTrue(path.is_file())
        payload = json.loads(path.read_text(encoding="utf-8"))
        self.assertEqual(payload["items"][0]["text"], "想画画")
        self.assertEqual(self.thread.path, "today_thread.json")

    def test_accepts_plain_directory(self):
        plain = self.tmp / "plain"
        thread = TodayThread(plain)
        self.assertTrue(thread.add("event", "用了路径", at=self.now))
        self.assertTrue((plain / "today_thread.json").is_file())

    def test_same_text_24h_dedupe(self):
        self.assertTrue(self.thread.add("event", "做了饭", at=self.now))
        # 同一句（含多余空白）24 小时内只留一条
        self.assertFalse(self.thread.add("event", " 做了饭 ", at=self.now + 600))
        self.assertFalse(self.thread.add("event", "做了饭", at=self.now + 3600))
        # 换一句就可以
        self.assertTrue(self.thread.add("event", "洗了碗", at=self.now + 700))
        rows = self.thread.recent(10, now=self.now + 800)
        self.assertEqual([row["text"] for row in rows], ["洗了碗", "做了饭"])

    def test_cross_day_clears(self):
        self.thread.add("event", "做了饭", at=self.now)
        self.assertEqual(len(self.thread.recent(10, now=self.now + 60)), 1)
        # 第二天：整条线清空（把「现在」推到第二天再读）
        tomorrow = self.now + 86400
        with frozen(tomorrow):
            self.assertEqual(self.thread.recent(10), [])
            self.assertEqual(self.thread.today_line(), "")
            self.assertTrue(self.thread.add("event", "新的一天"))
            self.assertEqual(len(self.thread.recent(10)), 1)

    def test_backfill_across_midnight_keeps_today(self):
        late = stamp_at(2026, 11, 9, 23, 55)
        early = stamp_at(2026, 11, 10, 0, 5)
        with frozen(early):
            self.assertTrue(self.thread.add("event", "今天凌晨的事", at=early))
            # 00:05 补记 23:55 的事：不能清空今天
            self.assertTrue(self.thread.add("event", "昨晚的晚饭", at=late))
            texts = [row["text"] for row in self.thread.recent(10)]
            self.assertIn("今天凌晨的事", texts)
            self.assertIn("昨晚的晚饭", texts)
            # 下一次调用还在（旧实现会把整条线清空）
            self.assertEqual(texts, [row["text"] for row in self.thread.recent(10)])
            payload = json.loads(
                (self.tmp / "today_thread.json").read_text(encoding="utf-8")
            )
            self.assertEqual(payload["day"], "2026-11-10")

    def test_backfill_on_stale_yesterday_file_starts_today(self):
        late = stamp_at(2026, 11, 9, 23, 55)
        early = stamp_at(2026, 11, 10, 0, 5)
        stale = TodayThread(self.tmp / "stale")
        with frozen(late):
            self.assertTrue(stale.add("event", "昨天的旧事", at=late))
        with frozen(early):
            # 文件还停在昨天、现在补记昨晚的事：day 不能退回昨天，
            # 刚写的那条也不能在下一次读时消失。
            self.assertTrue(stale.add("event", "昨晚的晚饭", at=late))
            payload = json.loads(
                (self.tmp / "stale" / "today_thread.json").read_text(encoding="utf-8")
            )
            self.assertEqual(payload["day"], "2026-11-10")
            self.assertEqual([row["text"] for row in stale.recent(10)], ["昨晚的晚饭"])

    def test_max_items_keeps_newest(self):
        for index in range(45):
            self.assertTrue(self.thread.add("event", "第%d件事" % index, at=self.now + index))
        rows = self.thread.recent(100, now=self.now + 100)
        self.assertEqual(len(rows), 40)
        self.assertEqual(rows[0]["text"], "第44件事")
        self.assertEqual(rows[-1]["text"], "第5件事")

    def test_today_line(self):
        self.assertEqual(self.thread.today_line(now=self.now), "")
        self.thread.add("event", "做了饭。", at=self.now)
        self.thread.add("thought", "想画画", at=self.now + 60)
        self.thread.add("plan", "明天出门", at=self.now + 120)
        self.assertEqual(
            self.thread.today_line(now=self.now + 200),
            "今天：做了饭、想画画、明天出门",
        )
        # 只取最近 6 条
        for index in range(6):
            self.thread.add("event", "后补%d" % index, at=self.now + 300 + index)
        line = self.thread.today_line(now=self.now + 400)
        self.assertNotIn("做了饭", line)
        self.assertTrue(line.startswith("今天："))

    def test_path_must_stay_inside_store(self):
        bad_paths = (
            "../outside.json",
            "..\\outside.json",
            "nested/../../outside.json",
            str(self.tmp / "absolute.json"),
            "/tmp/absolute.json",
            "C" + ":\\absolute.json",
        )
        for bad in bad_paths:
            with self.assertRaises(ValueError):
                TodayThread(self.store, path=bad)
        # 正常的子目录相对路径仍可用
        nested = TodayThread(self.store, path="nested/thread.json")
        self.assertEqual(nested.path, "nested/thread.json")


if __name__ == "__main__":
    unittest.main()
