# -*- coding: utf-8 -*-
"""Template-driven emotion tests: decay, triggers, soothe, cooldown."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from engine import emotion
from engine.chat import on_message
from engine.store import Store
from engine.tick import tick

SPEC = {
    "half_life_min": 10,
    "decay_to_baseline": True,
    "emotions": [
        {"id": "joy", "name": "开心", "baseline": 0.0, "half_life_min": 10},
        {"id": "annoy", "name": "恼", "baseline": 0.0, "half_life_min": 3.5},
    ],
    "triggers": [
        {"id": "praise", "match": ["好看", "厉害"], "effects": {"开心": 0.4, "羞": 0.2}},
        {"id": "tease", "match": ["笨蛋"], "effects": {"恼": 0.3}},
    ],
    "soothe": {"match": ["对不起"], "effects": {"恼": -0.3, "委屈": -0.2}},
    "cooldown": {"same_trigger_min": 30, "factor": 0.5},
}
TPL = {"emotion": SPEC}


class EmotionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="companion_emo_"))
        self.store = Store(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _set(self, name, value, ts):
        data = {"e": {name: {"i": value, "t": int(ts), "cause": "", "n": 1}}, "ts": int(ts)}
        self.store.write("emotion/emotion.json", data)

    def test_half_life_halves(self):
        self._set("开心", 0.8, 1000)
        value = emotion.current(self.store, now=1000 + 10 * 60, templates=TPL)["开心"]
        self.assertAlmostEqual(value, 0.4, places=2)

    def test_decays_toward_baseline_not_zero(self):
        spec = json.loads(json.dumps(SPEC))
        spec["emotions"][0]["baseline"] = 0.3
        self._set("开心", 0.9, 1000)
        value = emotion.current(self.store, now=1000 + 60 * 60,
                                templates={"emotion": spec})["开心"]
        self.assertGreater(value, 0.29)
        self.assertLess(value, 0.31)

    def test_floor_to_zero(self):
        self._set("恼", 0.03, 1000)
        value = emotion.current(self.store, now=1000 + 60 * 60, templates=TPL)["恼"]
        self.assertEqual(0.0, value)

    def test_trigger_moves_feelings(self):
        applied = emotion.observe(self.store, "你今天真好看", now=1000, templates=TPL)
        self.assertIn("praise", applied)
        values = emotion.current(self.store, now=1000, templates=TPL)
        self.assertAlmostEqual(values["开心"], 0.4, places=2)
        self.assertAlmostEqual(values["羞"], 0.2, places=2)

    def test_trigger_cooldown_dampens(self):
        emotion.observe(self.store, "好看", now=1000, templates=TPL)
        emotion.observe(self.store, "好看", now=1000 + 60, templates=TPL)  # 1 分钟后
        values = emotion.current(self.store, now=1000 + 61, templates=TPL)
        # 第二次只加了 0.4*0.5=0.2
        self.assertAlmostEqual(values["开心"], 0.6, places=1)

    def test_soothe_pushes_down(self):
        self._set("恼", 0.5, 1000)
        applied = emotion.observe(self.store, "对不起", now=1000, templates=TPL)
        self.assertIn("soothe", applied)
        values = emotion.current(self.store, now=1000, templates=TPL)
        self.assertAlmostEqual(values["恼"], 0.2, places=2)

    def test_unknown_emotion_in_effects_gets_created(self):
        emotion.observe(self.store, "好看", now=1000, templates=TPL)
        values = emotion.current(self.store, now=1000, templates=TPL)
        self.assertIn("羞", values)

    def test_empty_text_is_noop(self):
        self.assertEqual([], emotion.observe(self.store, "", now=1000, templates=TPL))

    def test_custom_template_changes_result(self):
        # current() 会把衰减写回，所以两次要各自重置状态再比。
        fast = {"emotion": json.loads(json.dumps(SPEC))}
        fast["emotion"]["emotions"][0]["half_life_min"] = 1
        slow = {"emotion": json.loads(json.dumps(SPEC))}
        slow["emotion"]["emotions"][0]["half_life_min"] = 120

        self._set("开心", 0.8, 1000)
        a = emotion.current(self.store, now=1000 + 10 * 60, templates=fast)["开心"]
        self._set("开心", 0.8, 1000)
        b = emotion.current(self.store, now=1000 + 10 * 60, templates=slow)["开心"]
        self.assertLess(a, b)

    def test_chat_bridge_applies_template(self):
        result = on_message(self.store, "你今天真好看", now=1000, templates=TPL,
                            remember=False, growth=False)
        self.assertIn("praise", result["emotions"])

    def test_tick_decays_with_template(self):
        self._set("开心", 0.8, 1000)
        tick(self.store, now=1000 + 10 * 60, templates=TPL)
        data = json.loads((self.tmp / "emotion" / "emotion.json").read_text(encoding="utf-8"))
        self.assertAlmostEqual(data["e"]["开心"]["i"], 0.4, places=2)


if __name__ == "__main__":
    unittest.main()
