# -*- coding: utf-8 -*-
"""Minimal sandbox contract test: 1 day + 1 script line, complete report."""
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

REPORT_FIELDS = (
    "run_id",
    "data_dir",
    "start",
    "end",
    "days",
    "step_minutes",
    "activity_before",
    "activity_after",
    "transitions",
    "mood_before",
    "mood_after",
    "emotion_before",
    "emotion_after",
    "memory_before",
    "memory_after",
    "timeline_before",
    "timeline_after",
    "script",
    "dialogue",
    "isolated",
    "prod_files",
    "prod_data_unchanged",
    "prod_changed",
    "errors",
    "temp_removed",
)

ROW_FIELDS = (
    "at",
    "text",
    "expect",
    "verdict",
    "note",
    "mood_before",
    "mood_after",
    "emotion_before",
    "emotion_after",
    "events",
    "hits",
)


class SandboxTest(unittest.TestCase):
    def test_one_day_one_line(self):
        with tempfile.TemporaryDirectory(prefix="companion_sandbox_script_") as tmp:
            script = Path(tmp) / "one.json"
            script.write_text(
                json.dumps(
                    [{"at": "+2h", "text": "我回来了", "expect": "情绪变好"}],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            env = os.environ.copy()
            env["PYTHONIOENCODING"] = "utf-8"
            proc = subprocess.run(
                [sys.executable, str(RUN), "--days", "1", "--script", str(script), "--json"],
                cwd=str(ROOT),
                capture_output=True,
                text=True,
                encoding="utf-8",
                errors="replace",
                timeout=90,
                env=env,
            )
            self.assertEqual(proc.returncode, 0, proc.stdout + proc.stderr)
            report = json.loads(proc.stdout)

        for key in REPORT_FIELDS:
            self.assertIn(key, report)

        self.assertEqual(report["days"], 1)
        self.assertEqual(report["script"]["entries"], 1)
        self.assertEqual(report["script"]["fed"], 1)
        self.assertEqual(len(report["dialogue"]), 1)
        row = report["dialogue"][0]
        for key in ROW_FIELDS:
            self.assertIn(key, row)
        self.assertEqual(row["text"], "我回来了")
        self.assertIn(row["verdict"], ("PASS", "差异", "未判"))

        self.assertTrue(report["isolated"])
        self.assertTrue(report["prod_data_unchanged"])
        self.assertEqual(report["prod_changed"], [])
        self.assertEqual(report["errors"], [])
        self.assertTrue(report["temp_removed"])
        self.assertFalse(Path(report["data_dir"]).exists())


if __name__ == "__main__":
    unittest.main()
