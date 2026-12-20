# -*- coding: utf-8 -*-
"""Module switches: turning a module off must actually stop it working."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from engine.chat import on_message
from engine.store import Store
from engine.tick import tick

TPL = {
    "emotion": {
        "half_life_min": 10,
        "decay_to_baseline": True,
        "emotions": [{"name": "开心", "baseline": 0.0, "half_life_min": 10}],
        "triggers": [{"id": "praise", "match": ["好看"], "effects": {"开心": 0.4}}],
        "soothe": {"match": [], "effects": {}},
        "cooldown": {"same_trigger_min": 0, "factor": 1.0},
    },
    "body": {
        "energy": {"start": 0.75, "decay_per_hour": 0.06, "sleep_recover_per_hour": 0.12,
                   "meal_recover": 0.15, "nap_recover": 0.2, "low_threshold": 0.25},
        "cycle": {"enabled": False},
        "sick": {"trigger": [], "probability": 0.0, "duration_hours": [1, 2]},
        "refuse": {"enabled": True, "pain_threshold": 0.9, "energy_threshold": 0.1},
    },
    "relation": {
        "promise": {"match": ["说好了"], "default_hours": 1, "max_open": 2},
        "broken": {"mood_delta": -0.1, "emotion": {}, "same_target_hours": 24},
        "sulk": {"max_rounds": 2},
        "makeup": {"match": ["抱歉"]},
    },
    "hobbies": {"slots": 1, "projects": [{"id": "p", "kind": "draw", "name": "画画",
                                          "steps": ["a", "b"], "minutes_per_step": 5}]},
    "proactive": {},
}
T0 = 1700000000


class ModuleSwitchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="companion_mod_"))
        self.store = Store(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _read(self, rel):
        return json.loads((self.tmp / rel).read_text(encoding="utf-8"))

    def test_emotion_off_stops_chat_effects(self):
        on_message(self.store, "你真好看", now=T0, templates=TPL, remember=False,
                   growth=False, modules={"emotion": False})
        self.assertFalse((self.tmp / "emotion" / "emotion.json").exists())

    def test_emotion_on_still_works(self):
        result = on_message(self.store, "你真好看", now=T0, templates=TPL, remember=False,
                            growth=False, modules={"emotion": True})
        self.assertIn("praise", result["emotions"])

    def test_body_off_leaves_energy_alone(self):
        self.store.write("rhythm/body.json", {"energy": 0.5, "updated_at": T0})
        tick(self.store, now=T0 + 3600, templates=TPL, modules={"body": False})
        self.assertAlmostEqual(0.5, self._read("rhythm/body.json")["energy"], places=3)

    def test_body_on_changes_energy(self):
        self.store.write("rhythm/body.json", {"energy": 0.5, "updated_at": T0})
        # T0+4h is the default schedule's study block, not a meal or sleep.
        tick(self.store, now=T0 + 4 * 3600, templates=TPL, modules={"body": True})
        self.assertLess(self._read("rhythm/body.json")["energy"], 0.5)

    def test_hobbies_off_does_not_advance(self):
        self.store.write("rhythm/state.json", {"activity": {"id": "draw"},
                                               "updated_at": T0, "_tick_at": T0})
        tick(self.store, now=T0 + 900, templates=TPL, modules={"hobbies": False})
        self.assertFalse((self.tmp / "hobbies.json").exists())

    def test_hobbies_on_advances(self):
        self.store.write("rhythm/state.json", {"activity": {"id": "draw"},
                                               "updated_at": T0, "_tick_at": T0})
        tick(self.store, now=T0 + 900, templates=TPL, modules={"hobbies": True})
        self.assertTrue((self.tmp / "hobbies.json").exists())

    def test_relation_off_ignores_promises(self):
        on_message(self.store, "说好了带我去", now=T0, templates=TPL, remember=False,
                   growth=False, modules={"relation": False})
        self.assertFalse((self.tmp / "relation.json").exists())

    def test_relation_on_records_promise(self):
        on_message(self.store, "说好了带我去", now=T0, templates=TPL, remember=False,
                   growth=False, modules={"relation": True})
        data = self._read("relation.json")
        self.assertEqual(1, len(data["promises"]))

    def test_emotion_decay_skipped_when_off(self):
        self.store.write("emotion/emotion.json",
                         {"e": {"开心": {"i": 0.8, "t": T0, "cause": "", "n": 1}}, "ts": T0})
        tick(self.store, now=T0 + 3600, templates=TPL, modules={"emotion": False})
        self.assertAlmostEqual(0.8, self._read("emotion/emotion.json")["e"]["开心"]["i"], places=3)

    def test_missing_modules_dict_means_all_on(self):
        result = on_message(self.store, "你真好看", now=T0, templates=TPL, remember=False,
                            growth=False)
        self.assertIn("praise", result["emotions"])


if __name__ == "__main__":
    unittest.main()
