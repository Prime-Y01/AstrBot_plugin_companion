"""The daily routine is a real, editable timetable in body.json."""

import copy
import importlib
import json
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from engine import template as templates_mod
from engine import template_edit
tick_mod = importlib.import_module("engine.tick")
from engine.store import Store
from engine.template import load


def at(hour, minute=0, second=0):
    return datetime(2026, 12, 20, hour, minute, second).timestamp()


class ScheduleTests(unittest.TestCase):
    def setUp(self):
        self.tpl = load(None)
        self.tmp = tempfile.TemporaryDirectory()
        self.store = Store(Path(self.tmp.name))

    def tearDown(self):
        self.tmp.cleanup()

    def custom(self):
        tpl = copy.deepcopy(self.tpl)
        tpl["body"]["schedule"]["items"] = [
            {"start": "08:00", "id": "eat", "label": "早餐"},
            {"start": "08:30", "id": "draw", "label": "画画"},
            {"start": "20:00", "id": "sleep", "label": "休息"},
        ]
        return tpl

    def test_default_schedule_is_cyclic_and_uses_next_boundary(self):
        cases = {
            at(3, 0): ("sleep", 4 * 3600),
            at(7, 0): ("eat", 40 * 60),
            at(7, 39, 30): ("eat", 30),
            at(7, 40): ("study", 4 * 3600 + 20 * 60),
            at(12, 0): ("eat", 40 * 60),
            at(23, 30): ("sleep", 7 * 3600 + 30 * 60),
        }
        for stamp, (aid, seconds) in cases.items():
            got_id, _, got_seconds = tick_mod._next_activity(stamp, self.tpl)
            self.assertEqual(aid, got_id, stamp)
            self.assertEqual(seconds, got_seconds, stamp)

    def test_editing_schedule_changes_tick_not_just_the_file(self):
        tpl = self.custom()
        tick_mod.tick(self.store, now=at(7, 55), templates=tpl)
        state = json.loads((Path(self.tmp.name) / "rhythm" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual("sleep", state["activity"]["id"])
        self.assertEqual(int(at(8, 0)), state["activity"]["expected_end"])
        tick_mod.tick(self.store, now=at(8, 0), templates=tpl)
        state = json.loads((Path(self.tmp.name) / "rhythm" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual("eat", state["activity"]["id"])
        self.assertEqual("早餐", state["activity"]["label"])
        self.assertEqual(int(at(8, 30)), state["activity"]["expected_end"])
        tick_mod.tick(self.store, now=at(8, 30), templates=tpl)
        state = json.loads((Path(self.tmp.name) / "rhythm" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual("draw", state["activity"]["id"])
        self.assertEqual(int(at(20, 0)), state["activity"]["expected_end"])

    def test_hot_template_change_realigns_activity_at_next_tick(self):
        tpl = self.custom()
        tick_mod.tick(self.store, now=at(9, 0), templates=tpl)
        tpl["body"]["schedule"]["items"][1] = {"start": "08:30", "id": "study", "label": "复习"}
        tick_mod.tick(self.store, now=at(9, 5), templates=tpl)
        state = json.loads((Path(self.tmp.name) / "rhythm" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual("study", state["activity"]["id"])
        self.assertEqual("复习", state["activity"]["label"])
        self.assertEqual(int(at(20, 0)), state["activity"]["expected_end"])

    def test_bad_schedule_override_falls_back_to_safe_default(self):
        tpl = self.tpl
        tpl["body"]["schedule"] = {"items": [{"start": "99:99", "id": "", "label": ""}]}
        aid, _, _ = tick_mod._next_activity(at(23, 30), tpl)
        self.assertEqual("sleep", aid)

    def test_editor_rejects_invalid_schedule_but_accepts_valid_edit(self):
        pkg = Path(__file__).resolve().parents[1] / "templates" / "persona"
        snap = template_edit.snapshot(Path(self.tmp.name) / "plugin", pkg)
        body = snap["files"]["body"]["data"]
        bad = copy.deepcopy(body)
        bad["schedule"]["items"][0]["start"] = "25:00"
        with self.assertRaises(template_edit.InvalidTemplate):
            template_edit.apply(Path(self.tmp.name) / "plugin", pkg, edits={"body": bad})
        duplicate = copy.deepcopy(body)
        duplicate["schedule"]["items"][1]["start"] = duplicate["schedule"]["items"][0]["start"]
        with self.assertRaises(template_edit.InvalidTemplate):
            template_edit.apply(Path(self.tmp.name) / "plugin", pkg, edits={"body": duplicate})
        empty = copy.deepcopy(body)
        empty["schedule"]["items"] = []
        with self.assertRaises(template_edit.InvalidTemplate):
            template_edit.apply(Path(self.tmp.name) / "plugin", pkg, edits={"body": empty})
        body["schedule"]["items"] = self.custom()["body"]["schedule"]["items"]
        saved = template_edit.apply(Path(self.tmp.name) / "plugin", pkg, edits={"body": body})
        self.assertEqual(["body"], saved["saved"])
        fresh = templates_mod.load(Path(self.tmp.name) / "plugin" / "persona")
        self.assertEqual("早餐", fresh["body"]["schedule"]["items"][0]["label"])

    def test_removed_unwired_fields_are_not_advertised(self):
        self.assertNotIn("sleep", self.tpl["body"])
        self.assertNotIn("refuse", self.tpl["body"])
        self.assertTrue(self.tpl["body"]["schedule"]["items"])


if __name__ == "__main__":
    unittest.main()
