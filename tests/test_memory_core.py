# -*- coding: utf-8 -*-
"""Built-in memory core: empty db, demo seed, module switch, no-faiss fallback."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from engine.chat import on_message
from engine.store import Store
from memory import retrieval
from memory.core import Core

T0 = 1700000000


class MemoryCoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="companion_core_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_empty_database_starts_empty(self):
        core = Core(self.tmp / "memory", demo=False, now=T0)
        self.assertEqual(0, core.count())
        self.assertEqual([], core.recall("随便什么", 3))
        self.assertTrue((self.tmp / "memory" / "memory.db").is_file())

    def test_demo_seed_visible(self):
        core = Core(self.tmp / "memory", demo=True, now=T0)
        self.assertEqual(6, core.count())
        self.assertTrue(any("怕黑" in row for row in core.recall("怕黑", 3)))

    def test_remember_and_recall(self):
        core = Core(self.tmp / "memory", demo=False, now=T0)
        self.assertIsNotNone(core.remember("他答应周日带我去面馆", kind="计划", now=T0))
        self.assertTrue(any("面馆" in row for row in core.recall("面馆", 2)))

    def test_forget_is_soft_delete(self):
        core = Core(self.tmp / "memory", demo=False, now=T0)
        fact_id = core.remember("一句要被删的话", now=T0)
        self.assertTrue(core.forget(fact_id))
        self.assertEqual(0, core.count())

    def test_export_shape_matches_panel(self):
        core = Core(self.tmp / "memory", demo=True, now=T0)
        target = self.tmp / "exports" / "memory_export.json"
        payload = core.refresh_export(target, now=T0)
        on_disk = json.loads(target.read_text(encoding="utf-8"))
        self.assertEqual(3, on_disk["version"])
        self.assertEqual(6, on_disk["stats"]["total"])
        self.assertIn("items", payload)
        item = on_disk["items"][0]
        for key in ("id", "text", "kind", "event_at", "refs"):
            self.assertIn(key, item)

    def test_chat_bridge_writes_into_core(self):
        store = Store(self.tmp)
        core = Core(self.tmp / "memory", demo=False, now=T0)
        on_message(store, "我最近总是很累", now=T0, remember=True, growth=False,
                   memory_interval=0, memory_core=core)
        self.assertGreaterEqual(core.count(), 1)

    def test_chat_without_core_does_not_create_db(self):
        store = Store(self.tmp)
        on_message(store, "我最近总是很累", now=T0, remember=True, growth=False,
                   memory_interval=0, memory_core=None)
        self.assertFalse((self.tmp / "memory" / "memory.db").exists())

    def test_recall_degrades_without_faiss(self):
        core = Core(self.tmp / "memory", demo=True, now=T0)
        original = retrieval.faiss
        retrieval.faiss = None
        try:
            rows = core.recall("怕黑", 3)
        finally:
            retrieval.faiss = original
        self.assertTrue(any("怕黑" in row for row in rows))

    def test_no_jieba_still_tokenizes(self):
        from memory import search as search_mod
        original = search_mod.jieba
        search_mod.jieba = None
        try:
            tokens = search_mod.tokenize("他说怕黑")
        finally:
            search_mod.jieba = original
        self.assertTrue(tokens.strip())


if __name__ == "__main__":
    unittest.main()
