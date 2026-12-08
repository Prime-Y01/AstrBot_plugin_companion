# -*- coding: utf-8 -*-
"""Embedded memory hooks: recall budget, owner-only writes, off means off."""

from __future__ import annotations

import asyncio
import sys
import tempfile
import types
import unittest
from pathlib import Path

# hooks 内部惰性 import astrbot 的 TextPart；单测环境没有 astrbot，注入一个假的
if "astrbot.core.agent.message" not in sys.modules:
    fake_msg = types.ModuleType("astrbot.core.agent.message")

    class _TextPart:
        def __init__(self, text=""):
            self.text = text
            self.temp = False

        def mark_as_temp(self):
            self.temp = True
            return self

    fake_msg.TextPart = _TextPart
    for name in ("astrbot", "astrbot.core", "astrbot.core.agent"):
        sys.modules.setdefault(name, types.ModuleType(name))
    sys.modules["astrbot.core.agent.message"] = fake_msg

from memory.core import Core  # noqa: E402
from memory.hooks import MemoryHooks  # noqa: E402

OWNER = "10001"


class FakeEvent:
    def __init__(self, text="记住我下周三要去南京出差", private=True, sender=OWNER, msg_id="m1"):
        self._text = text
        self._private = private
        self._sender = sender
        self.unified_msg_origin = "test:private:" + sender
        self.message_obj = types.SimpleNamespace(message_id=msg_id, timestamp=1700000000)

    def is_private_chat(self):
        return self._private

    def get_sender_id(self):
        return self._sender

    def get_message_str(self):
        return self._text


class FakeReq:
    def __init__(self):
        self.extra_user_content_parts = []


class FakeResp:
    def __init__(self, text="好的，我记住了。"):
        self.completion_text = text


class MemoryHookTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="companion_hooks_"))
        self.core = Core(self.tmp / "memory", demo=False)

    def _hooks(self, **cfg):
        config = {"memory_enabled": True, "memory_budget_tokens": 256,
                  "memory_min_score": 0.15}
        config.update(cfg)
        return MemoryHooks(str(self.core.db_path), OWNER, config)

    def test_write_then_recall(self):
        hooks = self._hooks()
        event = FakeEvent()
        atom = asyncio.run(hooks.remember(event, FakeResp()))
        self.assertIsNotNone(atom)
        # 换一条消息再召回（去重按 origin+msg_id，不影响召回）
        req = FakeReq()
        block = asyncio.run(hooks.recall(FakeEvent(text="南京出差是哪天", msg_id="m2"), req))
        self.assertIn("南京", block)
        self.assertEqual(1, len(req.extra_user_content_parts))
        self.assertTrue(req.extra_user_content_parts[0].temp)

    def test_group_chat_never_written(self):
        hooks = self._hooks()
        self.assertIsNone(asyncio.run(hooks.remember(FakeEvent(private=False), FakeResp())))

    def test_non_owner_never_written(self):
        hooks = self._hooks()
        self.assertIsNone(asyncio.run(hooks.remember(FakeEvent(sender="99999"), FakeResp())))

    def test_switch_off_returns_empty_and_writes_nothing(self):
        hooks = self._hooks(memory_enabled=False)
        event = FakeEvent()
        req = FakeReq()
        self.assertEqual("", asyncio.run(hooks.recall(event, req)))
        self.assertEqual([], req.extra_user_content_parts)
        self.assertIsNone(asyncio.run(hooks.remember(event, FakeResp())))

    def test_budget_is_character_counted(self):
        hooks = self._hooks()
        long_text = "记住我下周三要去南京出差" + "顺便看一下老朋友" * 20
        asyncio.run(hooks.remember(FakeEvent(text=long_text), FakeResp()))
        req = FakeReq()
        block = asyncio.run(hooks.recall(FakeEvent(text="南京", msg_id="m3"), req))
        self.assertLessEqual(len(block), 256)

    def test_budget_zero_means_no_block(self):
        hooks = self._hooks(memory_budget_tokens=0)
        req = FakeReq()
        self.assertEqual("", asyncio.run(hooks.recall(FakeEvent(), req)))
        self.assertEqual([], req.extra_user_content_parts)

    def test_store_error_returns_empty(self):
        hooks = self._hooks()
        hooks.store = types.SimpleNamespace(recall=lambda *a: (_ for _ in ()).throw(RuntimeError("down")))
        req = FakeReq()
        self.assertEqual("", asyncio.run(hooks.recall(FakeEvent(), req)))

    def test_forget_and_undo(self):
        hooks = self._hooks()
        atom = asyncio.run(hooks.remember(FakeEvent(), FakeResp()))
        self.assertTrue(asyncio.run(hooks.forget(atom)))
        self.assertTrue(asyncio.run(hooks.forget(atom, undo=True)))

    def test_no_owner_id_means_no_hooks(self):
        hooks = MemoryHooks(str(self.core.db_path), "", {"memory_enabled": True})
        req = FakeReq()
        self.assertEqual("", asyncio.run(hooks.recall(FakeEvent(), req)))
        self.assertIsNone(asyncio.run(hooks.remember(FakeEvent(), FakeResp())))


if __name__ == "__main__":
    unittest.main()
