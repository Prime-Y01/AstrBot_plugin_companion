# -*- coding: utf-8 -*-
"""Panel emotion cards follow whatever the state file contains."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from panel import server


class DynamicEmotionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="companion_panel_emo_"))
        (self.tmp / "emotion").mkdir(parents=True, exist_ok=True)
        self._old = server.DATA
        server.DATA = self.tmp

    def tearDown(self):
        server.DATA = self._old
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write(self, payload):
        (self.tmp / "emotion" / "emotion.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8")

    def test_custom_names_are_rendered(self):
        self._write({"e": {"生气": {"i": 0.6, "t": 1700000000, "cause": "被放鸽子", "n": 1},
                           "开心": {"i": 0.3, "t": 1700000000, "cause": "", "n": 1}}})
        out = server.build_emotions(1700000000)
        names = [row["name"] for row in out["emotions"]]
        self.assertEqual(["生气", "开心"], names)
        self.assertEqual("生气", out["strongest"])

    def test_custom_name_gets_a_color_and_default_half_life(self):
        self._write({"e": {"生气": {"i": 0.5, "t": 1700000000, "cause": "", "n": 1}}})
        row = server.build_emotions(1700000000)["emotions"][0]
        self.assertTrue(row["color"].startswith("#"))
        self.assertGreater(row["half_life"], 0)

    def test_empty_state_falls_back_to_classic_set(self):
        self._write({"e": {}})
        out = server.build_emotions(1700000000)
        self.assertEqual(list(server.EMOTIONS), [row["name"] for row in out["emotions"]])

    def test_cap_at_twelve(self):
        self._write({"e": {f"情绪{i}": {"i": 0.1, "t": 1700000000, "cause": "", "n": 1}
                           for i in range(20)}})
        out = server.build_emotions(1700000000)
        self.assertEqual(12, len(out["emotions"]))


if __name__ == "__main__":
    unittest.main()
