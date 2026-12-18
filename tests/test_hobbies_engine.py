# -*- coding: utf-8 -*-
"""Template-driven hobby tests: minutes accumulate, steps advance, no reset."""

from __future__ import annotations

import json
import shutil
import sqlite3
import tempfile
import unittest
from datetime import datetime
from pathlib import Path
from unittest.mock import patch

from engine import hobbies
from engine.chat import on_message
from engine.seed import seed
from engine.store import Store
from engine.template import load
from engine.tick import tick

SPEC = {
    "slots": 2,
    "resume_after_break": True,
    "projects": [
        {"id": "series", "kind": "watch", "name": "追一部番",
         "steps": ["第 1 集", "第 2 集", "第 3 集"], "minutes_per_step": 20},
        {"id": "drawing", "kind": "draw", "name": "画一幅画",
         "steps": ["线稿", "上色"], "minutes_per_step": 30},
    ],
    "continuity": {"days": 2},
}
TPL = {"hobbies": SPEC}
T0 = 1700000000


class HobbyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="companion_hob_"))
        self.store = Store(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _read(self):
        return json.loads((self.tmp / "hobbies.json").read_text(encoding="utf-8"))

    def test_minutes_accumulate_without_step(self):
        hobbies.advance(self.store, "watch", 10, now=T0, templates=TPL)
        self.assertEqual([], [r for r in hobbies.view(self.store, templates=TPL) if r["step"]])
        state = self._read()
        self.assertAlmostEqual(10.0, state["projects"]["series"]["minutes"], places=1)

    def test_step_advances_after_threshold(self):
        advanced = hobbies.advance(self.store, "watch", 20, now=T0, templates=TPL)
        self.assertEqual(["series"], advanced)
        rows = {r["id"]: r for r in hobbies.view(self.store, templates=TPL)}
        self.assertEqual(1, rows["series"]["step"])

    def test_interruption_keeps_progress(self):
        hobbies.advance(self.store, "watch", 15, now=T0, templates=TPL)
        hobbies.advance(self.store, "draw", 5, now=T0 + 3600, templates=TPL)   # 打断
        hobbies.advance(self.store, "watch", 5, now=T0 + 7200, templates=TPL)  # 接着看
        rows = {r["id"]: r for r in hobbies.view(self.store, templates=TPL)}
        self.assertEqual(1, rows["series"]["step"])

    def test_other_activity_does_nothing(self):
        self.assertEqual([], hobbies.advance(self.store, "eat", 60, now=T0, templates=TPL))
        self.assertFalse((self.tmp / "hobbies.json").exists()
                        and self._read().get("projects"))

    def test_done_project_stops_advancing(self):
        hobbies.advance(self.store, "draw", 60, now=T0, templates=TPL)
        hobbies.advance(self.store, "draw", 60, now=T0 + 60, templates=TPL)
        rows = {r["id"]: r for r in hobbies.view(self.store, templates=TPL)}
        self.assertTrue(rows["drawing"]["done"])
        self.assertEqual(2, rows["drawing"]["step"])

    def test_continuity_needs_every_day(self):
        today = datetime.fromtimestamp(T0).strftime("%Y-%m-%d")
        yesterday = datetime.fromtimestamp(T0 - 86400).strftime("%Y-%m-%d")
        state = {"projects": {"series": {"step": 1, "minutes": 0.0, "days": [yesterday, today]}}}
        self.store.write("hobbies.json", state)
        self.assertEqual(["追一部番"], hobbies.continuity(self.store, now=T0, templates=TPL))

    def test_continuity_breaks_on_gap(self):
        today = datetime.fromtimestamp(T0).strftime("%Y-%m-%d")
        self.store.write("hobbies.json", {"projects": {"series": {"step": 1, "minutes": 0.0,
                                                                 "days": [today]}}})
        self.assertEqual([], hobbies.continuity(self.store, now=T0, templates=TPL))

    def test_view_reports_total_steps(self):
        rows = {r["id"]: r for r in hobbies.view(self.store, templates=TPL)}
        self.assertEqual(3, rows["series"]["total"])
        self.assertEqual("追一部番", rows["series"]["name"])

    def test_different_template_changes_threshold(self):
        spec = json.loads(json.dumps(SPEC))
        spec["projects"][0]["minutes_per_step"] = 5
        advanced = hobbies.advance(self.store, "watch", 10, now=T0,
                                   templates={"hobbies": spec})
        self.assertEqual(["series"], advanced)
        rows = {r["id"]: r for r in hobbies.view(self.store, templates={"hobbies": spec})}
        self.assertEqual(2, rows["series"]["step"])

    def test_packaged_project_finishes_through_ticks_and_chat_after_restart(self):
        start = datetime(2026, 10, 5, 15).timestamp()
        tpl = load(Path(__file__).resolve().parents[1] / 'templates' / 'persona')
        seed(self.tmp, demo=False, now=start, profile={"her_name": "阿青"}, templates=tpl)
        tick(self.store, start, tpl)
        self.assertEqual("draw", self.store.read("rhythm/state.json")["activity"]["id"])
        on_message(self.store, "下午好", now=start + 1200, remember=False, templates=tpl)
        self.assertEqual(20, self._read()["projects"]["drawing"]["minutes"])
        restarted = Store(self.tmp)
        for minute in (30, 80, 100, 100, 120):
            tick(restarted, start + 60 * minute, tpl)
        with sqlite3.connect(restarted.path('growth/growth.db')) as db:
            self.assertEqual([(int(start + 6000), '2026-10-05', '阿青', '完成了「画一幅画」')],
                             db.execute("select ts,date,persona,text from milestones where source='hobby'").fetchall())

    def test_replay_recovers_across_json_and_sqlite_write_boundaries(self):
        self.store.write("rhythm/state.json", {"activity": {"id": "draw", "started": T0}, "_tick_at": T0})
        with patch('engine.growth.record', side_effect=OSError('interrupted before SQLite')):
            with self.assertRaises(OSError):
                tick(self.store, T0 + 3600, TPL)
        self.assertEqual(2, self._read()['projects']['drawing']['step'])
        # Interrupt acknowledgement after SQLite committed. On disk the event stays pending.
        original = self.store.write
        def fail_ack(rel, data):
            if rel == 'hobbies.json' and 'pending_growth' not in data:
                raise OSError('interrupted after SQLite')
            original(rel, data)
        with patch.object(self.store, 'write', side_effect=fail_ack):
            with self.assertRaises(OSError):
                tick(self.store, T0 + 3600, TPL)
        tick(Store(self.tmp), T0 + 3700, TPL)
        self.assertNotIn('pending_growth', self._read())
        with sqlite3.connect(self.store.path('growth/growth.db')) as db:
            self.assertEqual([(T0 + 3600,)], db.execute('select ts from milestones').fetchall())

    def test_late_tick_only_credits_old_activity_until_scheduled_end(self):
        self.store.write("rhythm/state.json", {"activity": {"id": "draw", "started": T0,
                          "expected_end": T0 + 600}, "_tick_at": T0})
        tick(self.store, T0 + 86400, TPL)
        self.assertEqual(10, self._read()['projects']['drawing']['minutes'])
        self.assertFalse(self.store.exists('growth/growth.db'))

    def test_growth_off_finishes_without_later_backfill(self):
        self.store.write("rhythm/state.json", {"activity": {"id": "draw", "started": T0}, "_tick_at": T0})
        tick(self.store, T0 + 3600, TPL, {"growth": False})
        tick(self.store, T0 + 3700, TPL)
        self.assertEqual(2, self._read()['projects']['drawing']['step'])
        self.assertFalse(self.store.exists('growth/growth.db'))


if __name__ == "__main__":
    unittest.main()
