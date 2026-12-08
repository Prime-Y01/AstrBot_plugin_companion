# -*- coding: utf-8 -*-
"""Memory hook tests: the package ships a hook, not a backend."""

from __future__ import annotations

import shutil
import tempfile
import unittest
from pathlib import Path

from engine import memory
from engine.store import Store


class FakeBackend:
    def __init__(self, rows=None, boom=False):
        self.rows = rows or []
        self.boom = boom
        self.seen = []

    def recall(self, query, limit=3):
        self.seen.append((query, limit))
        if self.boom:
            raise RuntimeError("backend down")
        return self.rows


class MemoryHookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="companion_mem_"))
        self.store = Store(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_no_backend_returns_empty(self):
        self.assertEqual([], memory.recall(self.store, "她答应过什么"))

    def test_backend_rows_returned(self):
        backend = FakeBackend(["他答应周日带我去面馆", "他怕黑"])
        self.assertEqual(
            ["他答应周日带我去面馆", "他怕黑"],
            memory.recall(self.store, "面馆", limit=2, backend=backend),
        )
        self.assertEqual([("面馆", 2)], backend.seen)

    def test_limit_applied(self):
        backend = FakeBackend(["a", "b", "c", "d"])
        self.assertEqual(["a", "b"], memory.recall(self.store, "x", limit=2, backend=backend))

    def test_blank_rows_dropped(self):
        backend = FakeBackend(["", "  ", "有效的一条"])
        self.assertEqual(["有效的一条"], memory.recall(self.store, "x", backend=backend))

    def test_backend_error_is_swallowed(self):
        backend = FakeBackend(boom=True)
        self.assertEqual([], memory.recall(self.store, "x", backend=backend))


if __name__ == "__main__":
    unittest.main()
