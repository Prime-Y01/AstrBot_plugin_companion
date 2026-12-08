# -*- coding: utf-8 -*-
"""Integration: a completely different persona template still runs clean.

This is the "someone else's character" test — different name, different
feelings, cycle switched on, proactive on, different hobby. Nothing may crash,
and the template values must actually show up in the state files.
"""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from engine import body, emotion, hobbies, relation, template
from engine.chat import on_message
from engine.seed import seed
from engine.store import Store
from engine.tick import tick

CUSTOM = {
    "example": {"name": "阿岑", "pronoun": "他", "gender": "male", "owner_call": "你"},
    "emotion": {
        "half_life_min": 5,
        "decay_to_baseline": True,
        "emotions": [
            {"id": "calm", "name": "平静", "baseline": 0.1, "half_life_min": 5},
            {"id": "anger", "name": "火大", "baseline": 0.0, "half_life_min": 2},
        ],
        "triggers": [{"id": "praise", "match": ["厉害"], "effects": {"平静": 0.3}}],
        "soothe": {"match": ["抱歉"], "effects": {"火大": -0.4}},
        "cooldown": {"same_trigger_min": 60, "factor": 0.5},
    },
    "relation": {
        "promise": {"match": ["说好了"], "default_hours": 1, "max_open": 2},
        "broken": {"mood_delta": -0.05, "emotion": {"火大": 0.2}, "same_target_hours": 24},
        "sulk": {"max_rounds": 1},
        "makeup": {"match": ["抱歉"]},
    },
    "body": {
        "energy": {"start": 0.5, "decay_per_hour": 0.1, "sleep_recover_per_hour": 0.2,
                   "meal_recover": 0.1, "nap_recover": 0.1, "low_threshold": 0.3},
        "cycle": {"enabled": True, "length_days": 10, "active_days": 2,
                  "intensity_curve": [0.5, 0.4], "energy_penalty": 0.05},
        "sick": {"trigger": ["淋雨"], "probability": 0.0, "duration_hours": [1, 2]},
        "refuse": {"enabled": True, "pain_threshold": 0.9, "energy_threshold": 0.05},
    },
    "proactive": {"enabled": True, "daily_cap": 2, "quiet_hours": ["00:00", "06:00"],
                  "min_score": 0.0, "same_topic_hours": 0},
    "hobbies": {
        "slots": 1,
        "projects": [{"id": "guitar", "kind": "draw", "name": "练吉他",
                      "steps": ["第 1 节", "第 2 节"], "minutes_per_step": 5}],
        "continuity": {"days": 1},
    },
}

T0 = 1700000000


class TemplateSwapTests(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp(prefix="companion_swap_"))
        self.store = Store(self.dir)
        self.tpl = template.load(self.dir)          # 先建空目录
        for name, payload in CUSTOM.items():
            (self.dir / f"{name}.json").write_text(
                json.dumps(payload, ensure_ascii=False), encoding="utf-8")
        self.tpl = template.load(self.dir)

    def tearDown(self):
        shutil.rmtree(self.dir, ignore_errors=True)

    def test_templates_load_without_warnings(self):
        self.assertEqual([], self.tpl["_warnings"])
        self.assertEqual("阿岑", self.tpl["example"]["name"])
        self.assertTrue(template.cycle_enabled(self.tpl))

    def test_name_follows_template(self):
        self.assertEqual("阿岑", template.resolve_name({}, self.tpl))
        self.assertEqual("他", template.pronoun(self.tpl))

    def test_seed_and_tick_run_clean(self):
        seed(self.dir, demo=False, templates=self.tpl, now=T0)
        for step in range(6):
            tick(self.store, now=T0 + step * 3600, templates=self.tpl)
        data = json.loads((self.dir / "rhythm" / "body.json").read_text(encoding="utf-8"))
        self.assertIn("energy", data)
        self.assertEqual(1, data["day"])       # 周期从第 1 天开始
        self.assertGreater(data["pain"], 0)    # 开启后第 1 天有强度

    def test_custom_emotion_names_land_in_state(self):
        seed(self.dir, demo=False, templates=self.tpl, now=T0)
        emotion.observe(self.store, "你真厉害", now=T0, templates=self.tpl)
        emotion.observe(self.store, "抱歉", now=T0, templates=self.tpl)
        data = json.loads((self.dir / "emotion" / "emotion.json").read_text(encoding="utf-8"))
        self.assertIn("平静", data["e"])
        self.assertIn("火大", data["e"])

    def test_custom_project_advances(self):
        seed(self.dir, demo=False, templates=self.tpl, now=T0)
        advanced = hobbies.advance(self.store, "draw", 10, now=T0, templates=self.tpl)
        self.assertEqual(["guitar"], advanced)

    def test_custom_promise_breaks(self):
        seed(self.dir, demo=False, templates=self.tpl, now=T0)
        out = relation.observe(self.store, "说好了带我去", now=T0, templates=self.tpl)
        self.assertTrue(out["promise"])
        broke = relation.check_broken(self.store, now=T0 + 2 * 3600, templates=self.tpl)
        self.assertEqual(1, len(broke))

    def test_chat_bridge_with_custom_template(self):
        seed(self.dir, demo=False, templates=self.tpl, now=T0)
        result = on_message(self.store, "你真厉害", now=T0, templates=self.tpl,
                            remember=False, growth=False)
        self.assertIn("praise", result["emotions"])
        self.assertEqual([], result["emotions"][1:])   # 只命中一次

    def test_refuse_threshold_follows_template(self):
        seed(self.dir, demo=False, templates=self.tpl, now=T0)
        self.store.write("rhythm/body.json", {"energy": 0.4, "pain": 0.1, "updated_at": T0})
        self.assertFalse(body.can_refuse(self.store, self.tpl, now=T0))


if __name__ == "__main__":
    unittest.main()
