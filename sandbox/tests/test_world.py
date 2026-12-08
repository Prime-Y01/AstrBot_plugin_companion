# -*- coding: utf-8 -*-
"""v1.6: weather / place / wallet / health + deterministic reply checks."""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / "sandbox" / "run.py"


def _run(args, timeout=120):
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    return subprocess.run(
        [sys.executable, str(RUN)] + list(args),
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
    )


class WorldReplyTest(unittest.TestCase):
    def _run_case(self, expect_reply):
        profile = {
            "start": "2026-11-11T08:00",
            "seed": 7,
            "state": {
                "activity": "lie", "health": "sick", "weather": "雨",
                "place": "医院", "wallet": 0, "mood": 0.25,
                "energy": 0.3, "with_owner": False,
            },
        }
        timeline = [
            {"at": "+1h", "say": "我不舒服", "expect": "关心/安慰",
             "expect_reply": expect_reply},
        ]
        with tempfile.TemporaryDirectory(prefix="companion_world_") as tmp:
            p = Path(tmp) / "profile.json"
            t = Path(tmp) / "timeline.json"
            p.write_text(json.dumps(profile, ensure_ascii=False), encoding="utf-8")
            t.write_text(json.dumps(timeline, ensure_ascii=False), encoding="utf-8")
            proc = _run([
                "--profile", str(p), "--timeline", str(t),
                "--days", "1", "--json",
                "--observe", "activity,health,weather,place,wallet,emotion,mood",
            ])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        return json.loads(proc.stdout)

    def test_world_fields_observed(self):
        data = self._run_case(["躺"])
        before = data["observations"]["before"]
        self.assertEqual(before["health"], "sick")
        self.assertEqual(before["weather"], "雨")
        self.assertEqual(before["place"], "医院")
        self.assertEqual(before["wallet"], 0.0)
        self.assertEqual(data["errors"], [])
        self.assertTrue(data["isolated"])
        self.assertTrue(data["prod_data_unchanged"])

    def test_reply_pass(self):
        data = self._run_case(["躺"])
        row = data["dialogue"][0]
        self.assertEqual(row["reply_verdict"], "PASS")
        self.assertIn("躺", row["reply"])
        self.assertEqual(row["reply_reason"], "health")

    def test_reply_diff(self):
        data = self._run_case(["绝对不可能出现的词"])
        self.assertEqual(data["dialogue"][0]["reply_verdict"], "差异")

    def test_bad_wallet_exits_2(self):
        with tempfile.TemporaryDirectory(prefix="companion_world_bad_") as tmp:
            p = Path(tmp) / "profile.json"
            p.write_text(json.dumps({
                "start": "2026-11-11T08:00", "seed": 1,
                "state": {"wallet": -1},
            }, ensure_ascii=False), encoding="utf-8")
            proc = _run(["--profile", str(p), "--days", "1"])
        self.assertEqual(proc.returncode, 2, proc.stderr)


if __name__ == "__main__":
    unittest.main()
