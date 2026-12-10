# -*- coding: utf-8 -*-
"""State injection and intimacy tone: what goes into the request, and what must not."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from engine import inject, intimacy
from engine.store import Store

T0 = 1700000000


class FakeRequest:
    def __init__(self, system_prompt=""):
        self.system_prompt = system_prompt
        self.extra_user_content_parts = []


class InjectTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="companion_inj_"))
        self.store = Store(self.tmp)
        self.store.write("rhythm/state.json", {"activity": {"id": "study", "label": "看书"}})
        self.store.write("rhythm/body.json", {"energy": 0.3, "updated_at": T0})
        self.store.write("mood.json", {"value": 0.55, "ts": T0})
        self.store.write("emotion/emotion.json",
                         {"e": {"开心": {"i": 0.6, "t": T0, "cause": "", "n": 1}}})

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_hint_has_facts_and_no_numbers(self):
        hint = inject.state_hint(self.store, modules={}, now=T0)
        self.assertIn("看书", hint)
        self.assertIn("有点累", hint)
        for digit in "0123456789%":
            self.assertNotIn(digit, hint)

    def test_body_off_removes_energy(self):
        hint = inject.state_hint(self.store, modules={"emotion": False, "relation": False,
                                                      "body": False}, now=T0)
        self.assertNotIn("累", hint)
        self.assertIn("看书", hint)

    def test_emotion_off_removes_mood(self):
        hint = inject.state_hint(self.store, modules={"body": False, "relation": False,
                                                      "emotion": False}, now=T0)
        self.assertNotIn("心情", hint)
        self.assertNotIn("开心", hint)

    def test_sulk_shows_up(self):
        self.store.write("relation.json", {"promises": [], "broken": [],
                                            "sulk": {"rounds": 1, "since": T0, "cause": "x"}})
        hint = inject.state_hint(self.store, modules={}, now=T0)
        self.assertIn("别扭", hint)

    def test_apply_uses_temporary_part_not_system_prompt(self):
        req = FakeRequest("原有的人设提示")
        inject.apply(req, "（状态）")
        self.assertEqual("原有的人设提示", req.system_prompt)
        texts = [part.text for part in req.extra_user_content_parts]
        self.assertIn("（状态）", texts)

    def test_apply_empty_hint_is_noop(self):
        req = FakeRequest("原样")
        inject.apply(req, "")
        self.assertEqual("原样", req.system_prompt)

    def test_no_state_no_hint(self):
        empty = Store(Path(tempfile.mkdtemp(dir=self.tmp)))
        self.assertEqual("", inject.state_hint(empty, modules={}, now=T0))


class IntimacyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="companion_int_"))
        self.store = Store(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_off_by_default_returns_nothing(self):
        self.assertEqual("", intimacy.tone_hint(self.store, False, True, True, "想你了"))

    def test_group_never_gets_it(self):
        self.assertEqual("", intimacy.tone_hint(self.store, True, True, False, "想你了"))

    def test_non_owner_never_gets_it(self):
        self.assertEqual("", intimacy.tone_hint(self.store, True, False, True, "想你了"))

    def test_neutral_topic_gets_nothing(self):
        for text in ("在吗", "吃了吗", "今天干嘛了", "我加班到现在"):
            self.assertEqual("", intimacy.tone_hint(self.store, True, True, True, text))

    def test_affectionate_private_owner_gets_one_line(self):
        line = intimacy.tone_hint(self.store, True, True, True, "想你了")
        self.assertTrue(line.startswith("（") and line.endswith("）"))
        for digit in "0123456789":
            self.assertNotIn(digit, line)

    def test_sensitivity_changes_wording_with_same_desire(self):
        intimacy.bump(self.store, desire=0.8, sensitivity=0.0)
        low = intimacy.tone_hint(self.store, True, True, True, "想你了")
        intimacy.clear(self.store)
        intimacy.bump(self.store, desire=0.8, sensitivity=0.9)
        high = intimacy.tone_hint(self.store, True, True, True, "想你了")
        self.assertNotEqual(low, high)
        for digit in "0123456789":
            self.assertNotIn(digit, high)

    def test_desire_alone_does_not_escalate(self):
        intimacy.bump(self.store, desire=1.0, sensitivity=0.0)
        line = intimacy.tone_hint(self.store, True, True, True, "想你了")
        self.assertNotIn("更近", line)  # 最强那档要敏感度配合

    def test_withdrawal_cancels_hint_and_resets(self):
        intimacy.bump(self.store, desire=0.9, sensitivity=0.9)
        self.assertEqual("", intimacy.tone_hint(self.store, True, True, True, "不要了"))
        self.assertTrue(intimacy.observe(self.store, True, True, True, "不要了"))
        self.assertEqual(0.0, intimacy._state(self.store)["desire"])

    def test_observe_raises_state_on_affection(self):
        before = intimacy._state(self.store)
        self.assertTrue(intimacy.observe(self.store, True, True, True, "想抱抱你"))
        after = intimacy._state(self.store)
        self.assertGreater(after["desire"], before["desire"])
        self.assertGreater(after["sensitivity"], before["sensitivity"])

    def test_observe_ignores_group_and_stranger(self):
        self.assertFalse(intimacy.observe(self.store, True, True, False, "想你了"))
        self.assertFalse(intimacy.observe(self.store, True, False, True, "想你了"))
        self.assertEqual(0.0, intimacy._state(self.store)["desire"])


if __name__ == "__main__":
    unittest.main()
