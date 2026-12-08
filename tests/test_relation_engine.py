# -*- coding: utf-8 -*-
"""Template-driven relation tests: promises, broken promises, sulking, make-up."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from engine import relation
from engine.store import Store

SPEC = {
    "promise": {"match": ["明天带你去", "周末一起"], "default_hours": 24, "max_open": 2},
    "broken": {"mood_delta": -0.1, "emotion": {"委屈": 0.3}, "same_target_hours": 72},
    "sulk": {"max_rounds": 2},
    "makeup": {"match": ["对不起", "是我不好"], "cooldown_min": 10},
    "disagree": {"enabled": True, "probability": 0.25, "topics": []},
}
TPL = {"relation": SPEC}
T0 = 1700000000


class RelationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="companion_rel_"))
        self.store = Store(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _read(self):
        return json.loads((self.tmp / "relation.json").read_text(encoding="utf-8"))

    def test_promise_recorded(self):
        out = relation.observe(self.store, "明天带你去吃面", now=T0, templates=TPL)
        self.assertTrue(out["promise"])
        self.assertEqual(1, len(relation.open_promises(self.store)))

    def test_no_cue_no_promise(self):
        relation.observe(self.store, "今天天气不错", now=T0, templates=TPL)
        self.assertEqual([], relation.open_promises(self.store))

    def test_max_open_respected(self):
        relation.observe(self.store, "明天带你去", now=T0, templates=TPL)
        relation.observe(self.store, "周末一起", now=T0 + 1, templates=TPL)
        relation.observe(self.store, "明天带你去", now=T0 + 2, templates=TPL)
        self.assertEqual(2, len(relation.open_promises(self.store)))

    def test_broken_after_due(self):
        relation.observe(self.store, "明天带你去", now=T0, templates=TPL)
        broke = relation.check_broken(self.store, now=T0 + 25 * 3600, templates=TPL)
        self.assertEqual(1, len(broke))
        self.assertEqual([], relation.open_promises(self.store))

    def test_not_broken_before_due(self):
        relation.observe(self.store, "明天带你去", now=T0, templates=TPL)
        self.assertEqual([], relation.check_broken(self.store, now=T0 + 3600, templates=TPL))

    def test_broken_lowers_mood_and_starts_sulk(self):
        self.store.write("mood.json", {"value": 0.7, "baseline": 0.62, "ts": T0})
        relation.observe(self.store, "明天带你去", now=T0, templates=TPL)
        relation.check_broken(self.store, now=T0 + 25 * 3600, templates=TPL)
        mood = json.loads((self.tmp / "mood.json").read_text(encoding="utf-8"))
        self.assertLess(mood["value"], 0.7)
        self.assertTrue(relation.sulk_active(self.store))

    def test_sulk_ends_after_max_rounds(self):
        self.store.write("mood.json", {"value": 0.7, "baseline": 0.62, "ts": T0})
        relation.observe(self.store, "明天带你去", now=T0, templates=TPL)
        relation.check_broken(self.store, now=T0 + 25 * 3600, templates=TPL)
        self.assertEqual("sulk", relation.note_owner_message(self.store, now=T0 + 1, templates=TPL))
        self.assertEqual("over", relation.note_owner_message(self.store, now=T0 + 2, templates=TPL))
        self.assertFalse(relation.sulk_active(self.store))

    def test_apology_clears_sulk(self):
        self.store.write("mood.json", {"value": 0.7, "baseline": 0.62, "ts": T0})
        relation.observe(self.store, "明天带你去", now=T0, templates=TPL)
        relation.check_broken(self.store, now=T0 + 25 * 3600, templates=TPL)
        out = relation.observe(self.store, "对不起", now=T0 + 26 * 3600, templates=TPL)
        self.assertTrue(out["made_up"])
        self.assertFalse(relation.sulk_active(self.store))

    def test_no_sulk_no_makeup(self):
        out = relation.observe(self.store, "对不起", now=T0, templates=TPL)
        self.assertFalse(out["made_up"])

    def test_custom_rounds_change_behaviour(self):
        spec = json.loads(json.dumps(SPEC))
        spec["sulk"]["max_rounds"] = 1
        self.store.write("mood.json", {"value": 0.7, "baseline": 0.62, "ts": T0})
        relation.observe(self.store, "明天带你去", now=T0, templates={"relation": spec})
        relation.check_broken(self.store, now=T0 + 25 * 3600, templates={"relation": spec})
        self.assertEqual("over", relation.note_owner_message(self.store, now=T0 + 1,
                                                             templates={"relation": spec}))


if __name__ == "__main__":
    unittest.main()
