# -*- coding: utf-8 -*-
"""Template-driven body tests: energy, optional cycle, sickness, refusal."""

from __future__ import annotations

import json
import random
import shutil
import tempfile
import unittest
from pathlib import Path

from engine import body
from engine.store import Store

BASE = {
    "energy": {
        "start": 0.75,
        "decay_per_hour": 0.06,
        "sleep_recover_per_hour": 0.12,
        "nap_recover": 0.2,
        "meal_recover": 0.15,
        "low_threshold": 0.25,
    },
    "cycle": False,
    "sleep": {"need_hours": 8},
    "sick": {"trigger": ["淋雨"], "probability": 1.0, "duration_hours": [12, 12], "pain_extra": 0.2,
             "energy_cap": 0.35},
    "refuse": {"enabled": True, "pain_threshold": 0.6, "energy_threshold": 0.2},
}


def tpl(cycle=None, **over):
    spec = json.loads(json.dumps(BASE))
    if cycle is not None:
        spec["cycle"] = cycle
    spec.update(over)
    return {"body": spec}


class BodyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="companion_body_"))
        self.store = Store(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _seed(self, energy=0.8, now=1700000000, **extra):
        data = {"energy": energy, "updated_at": int(now)}
        data.update(extra)
        self.store.write("rhythm/body.json", data)

    def _read(self):
        return json.loads((self.tmp / "rhythm" / "body.json").read_text(encoding="utf-8"))

    def test_energy_decays_while_awake(self):
        self._seed(0.8, 1700000000)
        body.advance(self.store, now=1700000000 + 3600, templates=tpl(), activity_id="study")
        self.assertAlmostEqual(0.74, self._read()["energy"], places=2)

    def test_sleep_recovers(self):
        self._seed(0.5, 1700000000)
        body.advance(self.store, now=1700000000 + 3600, templates=tpl(), activity_id="sleep")
        self.assertAlmostEqual(0.62, self._read()["energy"], places=2)

    def test_meal_pays_once(self):
        self._seed(0.5, 1700000000)
        body.advance(self.store, now=1700000000 + 60, templates=tpl(), activity_id="eat")
        first = self._read()["energy"]
        body.advance(self.store, now=1700000000 + 120, templates=tpl(), activity_id="eat")
        second = self._read()["energy"]
        self.assertGreater(first, 0.55)
        # 第二次同一活动不再加餐补，只按时间衰减
        self.assertLess(second, first + 0.01)

    def test_energy_clamped(self):
        self._seed(0.02, 1700000000)
        body.advance(self.store, now=1700000000 + 7200, templates=tpl(), activity_id="study")
        self.assertGreaterEqual(self._read()["energy"], 0.0)
        self._seed(0.99, 1700000100)
        body.advance(self.store, now=1700000100 + 600, templates=tpl(), activity_id="sleep")
        self.assertLessEqual(self._read()["energy"], 1.0)

    def test_cycle_off_by_default_writes_no_day(self):
        self._seed(0.8, 1700000000)
        body.advance(self.store, now=1700000000 + 60, templates=tpl(), activity_id="study")
        data = self._read()
        self.assertNotIn("start", data)
        self.assertEqual(0.0, data["pain"])

    def test_cycle_on_marks_active_days(self):
        cycle = {"enabled": True, "length_days": 28, "active_days": 3,
                 "intensity_curve": [0.8, 0.9, 0.7], "energy_penalty": 0.1}
        self._seed(0.8, 1700000000)
        body.advance(self.store, now=1700000000, templates=tpl(cycle), activity_id="study")
        data = self._read()
        self.assertEqual(1, data["day"])
        self.assertAlmostEqual(0.8, data["pain"], places=2)  # 第 1 天取 curve[0]
        self.assertAlmostEqual(0.7, data["energy"], places=2)  # 0.8 - 0.1 惩罚

    def test_cycle_rolls_over_after_length(self):
        cycle = {"enabled": True, "length_days": 3, "active_days": 1,
                 "intensity_curve": [0.8], "energy_penalty": 0.0}
        self._seed(0.8, 1700000000, start=1700000000 - 10 * 86400, length=3)
        body.advance(self.store, now=1700000000, templates=tpl(cycle), activity_id="study")
        self.assertEqual(1, self._read()["day"])

    def test_sickness_caps_energy_and_adds_pain(self):
        self._seed(0.9, 1700000000)
        body.on_message(self.store, "我在淋雨", now=1700000000, templates=tpl(),
                        rng=random.Random(1))
        body.advance(self.store, now=1700000000 + 60, templates=tpl(), activity_id="study")
        data = self._read()
        self.assertLessEqual(data["energy"], 0.35)
        self.assertGreaterEqual(data["pain"], 0.2)

    def test_sickness_probability_zero_never_fires(self):
        spec = tpl()
        spec["body"]["sick"]["probability"] = 0.0
        self.assertEqual("", body.on_message(self.store, "淋雨", now=1700000000, templates=spec,
                                             rng=random.Random(1)))

    def test_refuse_by_pain(self):
        self._seed(0.9, 1700000000, pain=0.7)
        self.assertTrue(body.can_refuse(self.store, tpl(), now=1700000000))

    def test_refuse_by_low_energy(self):
        self._seed(0.1, 1700000000)
        self.assertTrue(body.can_refuse(self.store, tpl(), now=1700000000))

    def test_refuse_can_be_disabled(self):
        spec = tpl()
        spec["body"]["refuse"]["enabled"] = False
        self._seed(0.05, 1700000000, pain=0.9)
        self.assertFalse(body.can_refuse(self.store, spec, now=1700000000))

    def test_low_energy_threshold_from_template(self):
        self._seed(0.3, 1700000000)
        self.assertFalse(body.is_low(self.store, tpl(), now=1700000000))
        strict = tpl()
        strict["body"]["energy"]["low_threshold"] = 0.5
        self.assertTrue(body.is_low(self.store, strict, now=1700000000))

    def test_switch_energy_numbers_by_template(self):
        self._seed(0.8, 1700000000)
        fast = tpl()
        fast["body"]["energy"]["decay_per_hour"] = 0.3
        body.advance(self.store, now=1700000000 + 3600, templates=fast, activity_id="study")
        fast_value = self._read()["energy"]
        self._seed(0.8, 1700000000)
        body.advance(self.store, now=1700000000 + 3600, templates=tpl(), activity_id="study")
        slow_value = self._read()["energy"]
        self.assertLess(fast_value, slow_value)


if __name__ == "__main__":
    unittest.main()
