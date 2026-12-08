# -*- coding: utf-8 -*-
"""HTTP memory adapter tests: all failures degrade to empty, never raise."""

from __future__ import annotations

import unittest

from engine.memory_http import HttpMemory


class FakeTransport:
    def __init__(self, reply=None, boom=False):
        self.reply = reply
        self.boom = boom
        self.calls = []

    def __call__(self, method, url, payload, timeout):
        self.calls.append((method, url, dict(payload or {}), timeout))
        if self.boom:
            raise OSError("down")
        return self.reply


class HttpMemoryTests(unittest.TestCase):
    def test_recall_items(self):
        transport = FakeTransport({"items": ["他怕黑", "他答应过面馆"]})
        backend = HttpMemory("http://127.0.0.1:8790", transport=transport)
        self.assertEqual(["他怕黑", "他答应过面馆"], backend.recall("面馆", limit=2))
        self.assertEqual("/recall", transport.calls[0][1].split("8790")[-1])

    def test_recall_accepts_results_and_dicts(self):
        transport = FakeTransport({"results": [{"text": "a"}, {"content": "b"}, {"x": 1}, ""]})
        backend = HttpMemory("http://x", transport=transport)
        self.assertEqual(["a", "b"], backend.recall("q"))

    def test_recall_respects_limit(self):
        transport = FakeTransport({"items": ["1", "2", "3", "4"]})
        backend = HttpMemory("http://x", transport=transport)
        self.assertEqual(["1", "2"], backend.recall("q", limit=2))

    def test_service_down_returns_empty(self):
        backend = HttpMemory("http://x", transport=FakeTransport(boom=True))
        self.assertEqual([], backend.recall("q"))

    def test_bad_payload_returns_empty(self):
        backend = HttpMemory("http://x", transport=FakeTransport({"items": 42}))
        self.assertEqual([], backend.recall("q"))

    def test_bad_scheme_returns_empty(self):
        backend = HttpMemory("ftp://nope")
        self.assertEqual([], backend.recall("q"))

    def test_remember_and_forget(self):
        transport = FakeTransport({"ok": True})
        backend = HttpMemory("http://x", transport=transport)
        self.assertTrue(backend.remember("一句", kind="事件"))
        self.assertTrue(backend.forget("id-1"))
        self.assertEqual(["kind", "text"], sorted(transport.calls[0][2].keys()))

    def test_timeout_is_passed(self):
        transport = FakeTransport({"items": []})
        backend = HttpMemory("http://x", timeout=1.5, transport=transport)
        backend.recall("q")
        self.assertEqual(1.5, transport.calls[0][3])


if __name__ == "__main__":
    unittest.main()
