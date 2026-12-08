# -*- coding: utf-8 -*-
"""v1.5 配置面测试：seed 复现、state 白名单退出码、6 个预设各跑 1 天。

这些用例全部走 ``sandbox/run.py`` 的 CLI（子进程），因为验收关心的是
``--profile`` / ``--timeline`` / ``--preset`` / ``--observe`` 的对外行为，
以及退出码。
"""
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
PRESETS = ("daily", "away3d", "quarrel", "preperiod", "sick", "reunion")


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


class SandboxConfigTest(unittest.TestCase):
    def test_same_seed_reports_are_identical(self):
        """同 start + 同 seed + 同 timeline，两次报告逐字段相同。"""
        profile = {
            "start": "2026-11-10T23:30",
            "seed": 12345,
            "state": {
                "activity": "lie",
                "energy": 0.72,
                "cycle_day": 27,
                "desire": 0.9,
                "mood": 0.4,
                "with_owner": True,
                "location": "home",
            },
        }
        timeline = [
            {"at": "+0m", "set": {"energy": 0.2}},
            {"at": "+30m", "say": "我回来了", "expect": "情绪变好"},
            {"at": "2026-11-11T08:00", "say": "早", "expect": "打招呼"},
        ]
        with tempfile.TemporaryDirectory(prefix="companion_sandbox_cfg_") as tmp:
            profile_path = Path(tmp) / "profile.json"
            timeline_path = Path(tmp) / "timeline.json"
            profile_path.write_text(json.dumps(profile, ensure_ascii=False), encoding="utf-8")
            timeline_path.write_text(json.dumps(timeline, ensure_ascii=False), encoding="utf-8")
            args = [
                "--profile", str(profile_path),
                "--timeline", str(timeline_path),
                "--observe", "activity,emotion,desire,memory_count,energy,cycle_day,mood,with_owner,location",
                "--days", "1",
                "--json",
            ]
            first = _run(args)
            second = _run(args)
            self.assertEqual(first.returncode, 0, first.stderr)
            self.assertEqual(second.returncode, 0, second.stderr)
            report_a = json.loads(first.stdout)
            report_b = json.loads(second.stdout)
            self.assertEqual(report_a, report_b)

        self.assertEqual(report_a["errors"], [])
        self.assertEqual(report_a["seed"], 12345)
        self.assertIsNone(report_a["preset"])
        self.assertEqual(
            report_a["observe"],
            ["activity", "emotion", "desire", "memory_count", "energy",
             "cycle_day", "mood", "with_owner", "location"],
        )

        # profile 的初始状态确实落地，observe 看得到。
        before = report_a["observations"]["before"]
        after = report_a["observations"]["after"]
        self.assertEqual(before["activity"], "lie")
        self.assertAlmostEqual(before["energy"], 0.72, places=3)
        self.assertAlmostEqual(before["desire"], 0.9, places=3)
        self.assertAlmostEqual(before["mood"], 0.4, places=3)
        self.assertTrue(before["with_owner"])
        self.assertEqual(before["location"], "home")
        # 体力自 v0.5 起由引擎按模板推进，不再冻结在 set 值；只校验它是合法值。
        self.assertGreaterEqual(after["energy"], 0.0)
        self.assertLessEqual(after["energy"], 1.0)

        # set 与 say 都在报告里，at 的两种写法都生效。
        kinds = [row["kind"] for row in report_a["dialogue"]]
        self.assertEqual(kinds, ["set", "say", "say"])
        self.assertEqual(report_a["dialogue"][0]["verdict"], "已应用")
        self.assertAlmostEqual(
            report_a["dialogue"][0]["changes"]["energy"]["before"], 0.72, places=3
        )
        self.assertAlmostEqual(
            report_a["dialogue"][0]["changes"]["energy"]["after"], 0.2, places=3
        )
        stamps = [row["at"] for row in report_a["dialogue"]]
        self.assertEqual(stamps[1], "2026-11-11T00:00:00+08:00")
        self.assertEqual(stamps[2], "2026-11-11T08:00:00+08:00")
        self.assertEqual(report_a["script"]["fed"], 2)
        self.assertEqual(report_a["script"]["applied_sets"], 1)

        self.assertTrue(report_a["isolated"])
        self.assertTrue(report_a["prod_data_unchanged"])
        self.assertEqual(report_a["prod_changed"], [])
        self.assertTrue(report_a["temp_removed"])
        self.assertFalse(Path(report_a["data_dir"]).exists())

    def test_unsupported_state_field_exits_2(self):
        """profile.state 和 timeline.set 的未支持字段都必须 exit 2。"""
        with tempfile.TemporaryDirectory(prefix="companion_sandbox_bad_") as tmp:
            profile_path = Path(tmp) / "profile.json"
            profile_path.write_text(
                json.dumps(
                    {
                        "start": "2026-11-10T23:30",
                        "seed": 7,
                        "state": {"blood": "rain"},
                    },
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            bad_profile = _run(
                ["--profile", str(profile_path), "--days", "1", "--json"]
            )
            self.assertEqual(bad_profile.returncode, 2, bad_profile.stdout + bad_profile.stderr)
            self.assertIn("blood", bad_profile.stderr)
            self.assertIn("不支持", bad_profile.stderr)
            self.assertEqual(bad_profile.stdout.strip(), "")

            good_profile = Path(tmp) / "good.json"
            good_profile.write_text(
                json.dumps({"start": "2026-11-10T23:30", "seed": 7}, ensure_ascii=False),
                encoding="utf-8",
            )
            timeline_path = Path(tmp) / "timeline.json"
            timeline_path.write_text(
                json.dumps(
                    [{"at": "+0m", "set": {"blood": "rain"}}],
                    ensure_ascii=False,
                ),
                encoding="utf-8",
            )
            bad_set = _run(
                [
                    "--profile", str(good_profile),
                    "--timeline", str(timeline_path),
                    "--days", "1",
                    "--json",
                ]
            )
            self.assertEqual(bad_set.returncode, 2, bad_set.stdout + bad_set.stderr)
            self.assertIn("blood", bad_set.stderr)
            self.assertIn("不支持", bad_set.stderr)

            bad_observe = _run(
                ["--profile", str(good_profile), "--observe", "blood", "--days", "1"]
            )
            self.assertEqual(bad_observe.returncode, 2, bad_observe.stderr)
            self.assertIn("blood", bad_observe.stderr)

    def test_all_presets_run_one_day(self):
        """6 个预设各跑 1 天：退出码 0、无运行错误、报告标明预设与 seed。"""
        for name in PRESETS:
            with self.subTest(preset=name):
                proc = _run(["--preset", name, "--days", "1", "--json"])
                self.assertEqual(proc.returncode, 0, "%s: %s" % (name, proc.stderr))
                report = json.loads(proc.stdout)
                self.assertEqual(report["errors"], [], name)
                self.assertEqual(report["preset"], name)
                self.assertIsInstance(report["seed"], int)
                self.assertEqual(report["script"]["source"], "preset")
                self.assertGreaterEqual(report["script"]["entries"], 1)
                self.assertGreaterEqual(len(report["dialogue"]), 1)
                self.assertTrue(report["isolated"])
                self.assertTrue(report["prod_data_unchanged"])
                self.assertTrue(report["temp_removed"])
                self.assertFalse(Path(report["data_dir"]).exists())

    def test_observe_subset(self):
        """--observe 只输出点名的字段，顺序按用户给的来。"""
        proc = _run(
            ["--preset", "preperiod", "--observe", "cycle_day,activity", "--days", "1", "--json"]
        )
        self.assertEqual(proc.returncode, 0, proc.stderr)
        report = json.loads(proc.stdout)
        self.assertEqual(report["observe"], ["cycle_day", "activity"])
        self.assertEqual(list(report["observations"]["before"]), ["cycle_day", "activity"])
        self.assertEqual(report["observations"]["before"]["cycle_day"], 27)
        self.assertEqual(list(report["observations"]["after"]), ["cycle_day", "activity"])


if __name__ == "__main__":
    unittest.main()
