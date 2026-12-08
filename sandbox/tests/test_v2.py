# -*- coding: utf-8 -*-
"""v2: snapshot -> restore -> A/B compare, all through the public CLI."""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
RUN = ROOT / "sandbox" / "run.py"
SNAPSHOTS = ROOT / "sandbox" / "snapshots"


def _run(args, timeout=120):
    env = os.environ.copy()
    env["PYTHONIOENCODING"] = "utf-8"
    proc = subprocess.run(
        [sys.executable, str(RUN)] + list(args),
        cwd=str(ROOT),
        capture_output=True,
        text=True,
        encoding="utf-8",
        errors="replace",
        timeout=timeout,
        env=env,
    )
    return proc


class SandboxV2Test(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.name = "v2test_%d" % os.getpid()
        proc = _run(["--preset", "daily", "--days", "1", "--snapshot", cls.name, "--json"])
        if proc.returncode != 0:
            raise AssertionError(proc.stdout + proc.stderr)
        cls.report = json.loads(proc.stdout)

    @classmethod
    def tearDownClass(cls):
        shutil.rmtree(SNAPSHOTS / cls.name, ignore_errors=True)

    def test_snapshot_saved(self):
        self.assertEqual(self.report["errors"], [])
        self.assertEqual(self.report["snapshot"]["name"], self.name)
        self.assertTrue((SNAPSHOTS / self.name / "data").is_dir())
        self.assertTrue(self.report["prod_data_unchanged"])

    def test_restore(self):
        proc = _run(["--restore", self.name, "--days", "1", "--json"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertEqual(data["restored_from"], self.name)
        self.assertEqual(data["errors"], [])
        self.assertTrue(data["isolated"])
        self.assertTrue(data["prod_data_unchanged"])
        self.assertEqual(data["prod_changed"], [])

    def test_compare_same_snapshot(self):
        proc = _run(["--compare", self.name, self.name, "--days", "1", "--json"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        data = json.loads(proc.stdout)
        self.assertTrue(data["compare"]["same"])
        self.assertEqual(data["compare"]["diff"], {})
        self.assertTrue(data["prod_data_unchanged"])

    def test_list_snapshots(self):
        proc = _run(["--list-snapshots"])
        self.assertEqual(proc.returncode, 0, proc.stderr)
        names = [row["name"] for row in json.loads(proc.stdout)]
        self.assertIn(self.name, names)


if __name__ == "__main__":
    unittest.main()
