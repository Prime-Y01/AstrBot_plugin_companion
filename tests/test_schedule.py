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
            {"start": "08:00", "id": "meal", "label": "早餐", "location": "补给站", "away": False, "energy_per_hour": -0.01, "energy_on_enter": 0.1},
            {"start": "08:30", "id": "build", "label": "组装模型", "location": "工作台", "away": False, "energy_per_hour": -0.02, "energy_on_enter": 0},
            {"start": "20:00", "id": "recharge", "label": "休眠", "location": "充电仓", "away": False, "energy_per_hour": 0.3, "energy_on_enter": 0},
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
        self.assertEqual("recharge", state["activity"]["id"])
        self.assertEqual(int(at(8, 0)), state["activity"]["expected_end"])
        tick_mod.tick(self.store, now=at(8, 0), templates=tpl)
        state = json.loads((Path(self.tmp.name) / "rhythm" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual("meal", state["activity"]["id"])
        self.assertEqual("早餐", state["activity"]["label"])
        self.assertEqual(int(at(8, 30)), state["activity"]["expected_end"])
        tick_mod.tick(self.store, now=at(8, 30), templates=tpl)
        state = json.loads((Path(self.tmp.name) / "rhythm" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual("build", state["activity"]["id"])
        self.assertEqual(int(at(20, 0)), state["activity"]["expected_end"])

    def test_hot_template_change_realigns_activity_at_next_tick(self):
        tpl = self.custom()
        tick_mod.tick(self.store, now=at(9, 0), templates=tpl)
        tpl["body"]["schedule"]["items"][1] = {"start": "08:30", "id": "study", "label": "复习", "location": "工作台", "away": False, "energy_per_hour": -0.02, "energy_on_enter": 0}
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

    def test_custom_nonhuman_activities_drive_room_energy_and_hobby(self):
        tpl = self.custom()
        tpl["hobbies"]["projects"] = [{
            "id": "model", "activity_id": "build", "name": "组装模型",
            "steps": ["骨架", "完成"], "minutes_per_step": 30,
        }]
        tpl["body"]["energy"]["start"] = 0.5
        tick_mod.tick(self.store, now=at(8, 30), templates=tpl)
        now_file = json.loads((Path(self.tmp.name) / "now.json").read_text(encoding="utf-8"))
        self.assertEqual("工作台", now_file["room"]["name"])  # from the block's own location
        self.assertEqual("home", now_file["place"]["kind"])
        tick_mod.tick(self.store, now=at(9, 0), templates=tpl)
        hobby = json.loads((Path(self.tmp.name) / "hobbies.json").read_text(encoding="utf-8"))
        self.assertEqual(1, hobby["projects"]["model"]["step"])  # custom id advances the project
        body = json.loads((Path(self.tmp.name) / "rhythm" / "body.json").read_text(encoding="utf-8"))
        self.assertLess(body["energy"], 0.5)  # drain rate came from this custom block
        tick_mod.tick(self.store, now=at(20, 0), templates=tpl)
        now_file = json.loads((Path(self.tmp.name) / "now.json").read_text(encoding="utf-8"))
        self.assertEqual("充电仓", now_file["room"]["name"])
        state = json.loads((Path(self.tmp.name) / "rhythm" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual("recharge", state["activity"]["id"])
        body_path = Path(self.tmp.name) / "rhythm" / "body.json"
        body = json.loads(body_path.read_text(encoding="utf-8"))
        body["energy"] = 0.2
        body_path.write_text(json.dumps(body), encoding="utf-8")
        before = 0.2
        tick_mod.tick(self.store, now=at(21, 0), templates=tpl)
        after = json.loads(body_path.read_text(encoding="utf-8"))["energy"]
        self.assertGreater(after, before)  # this custom block recovers energy despite not being called "sleep"

    def test_outdoor_flag_controls_place_without_magic_activity_ids(self):
        tpl = self.custom()
        tpl["body"]["schedule"]["items"][1].update(location="巡检路线", away=True)
        tick_mod.tick(self.store, now=at(8, 30), templates=tpl)
        now_file = json.loads((Path(self.tmp.name) / "now.json").read_text(encoding="utf-8"))
        self.assertEqual("巡检路线", now_file["place"]["name"])
        self.assertEqual("outdoor", now_file["place"]["kind"])

    def test_schedule_can_be_switched_off_and_on_independently(self):
        tpl = self.custom()
        tick_mod.tick(self.store, now=at(8, 30), templates=tpl)
        tpl["body"]["schedule"]["enabled"] = False
        tick_mod.tick(self.store, now=at(9, 0), templates=tpl)
        state = json.loads((Path(self.tmp.name) / "rhythm" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual("idle", state["activity"]["id"])
        self.assertEqual("", state["activity"]["label"])
        self.assertEqual(0, state["activity"]["expected_end"])
        # Re-enabling resumes the block that is current at that local time.
        tpl["body"]["schedule"]["enabled"] = True
        tick_mod.tick(self.store, now=at(9, 5), templates=tpl)
        state = json.loads((Path(self.tmp.name) / "rhythm" / "state.json").read_text(encoding="utf-8"))
        self.assertEqual("build", state["activity"]["id"])
        self.assertEqual(int(at(20, 0)), state["activity"]["expected_end"])

    def test_custom_world_names_and_optional_map_place(self):
        tpl = self.custom()
        tpl["body"]["world"] = {"home_name": "基地", "district": "港区"}
        tpl["body"]["schedule"]["items"][0].update(location="补给舱", map_place="生活区")
        tpl["body"]["schedule"]["items"][1].update(location="装配线", map_place="")
        tick_mod.tick(self.store, now=at(8, 0), templates=tpl)
        now_file = json.loads((Path(self.tmp.name) / "now.json").read_text(encoding="utf-8"))
        self.assertEqual("生活区", now_file["place"]["name"])
        self.assertEqual("补给舱", now_file["room"]["name"])
        self.assertEqual("港区", now_file["place"]["district"])
        tick_mod.tick(self.store, now=at(8, 30), templates=tpl)
        now_file = json.loads((Path(self.tmp.name) / "now.json").read_text(encoding="utf-8"))
        self.assertEqual("基地", now_file["place"]["name"])  # empty map_place falls back to world.home_name
        self.assertEqual("装配线", now_file["room"]["name"])
        self.assertEqual("港区", now_file["place"]["district"])

    def test_editor_allows_empty_items_only_when_schedule_disabled(self):
        pkg = Path(__file__).resolve().parents[1] / "templates" / "persona"
        plugin_dir = Path(self.tmp.name) / "plugin_disabled"
        snap = template_edit.snapshot(plugin_dir, pkg)
        body = snap["files"]["body"]["data"]
        body["schedule"]["enabled"] = False
        body["schedule"]["items"] = []
        template_edit.apply(plugin_dir, pkg, edits={"body": body})
        body["schedule"]["enabled"] = True
        with self.assertRaises(template_edit.InvalidTemplate):
            template_edit.apply(plugin_dir, pkg, edits={"body": body})

    def test_imported_place_library_enriches_matching_location(self):
        tpl = self.custom()
        tpl["body"]["world"] = {"home_name": "基地", "district": "", "places": [
            {"name": "装配线", "address": "现实路 1 号", "district": "测试区",
             "latitude": 31.23, "longitude": 121.47}
        ]}
        tpl["body"]["schedule"]["items"][1]["location"] = "装配线"
        tick_mod.tick(self.store, now=at(8, 30), templates=tpl)
        now_file = json.loads((Path(self.tmp.name) / "now.json").read_text(encoding="utf-8"))
        self.assertEqual("装配线", now_file["room"]["name"])
        self.assertEqual("现实路 1 号", now_file["place"]["address"])
        self.assertEqual("测试区", now_file["place"]["district"])
        self.assertEqual(31.23, now_file["place"]["latitude"])
        self.assertEqual(121.47, now_file["place"]["longitude"])

    def test_chinese_activity_and_hobby_ids_work_end_to_end(self):
        tpl = self.custom()
        tpl["body"]["schedule"]["items"][1].update(id="组装模型", label="模型时间")
        tpl["hobbies"]["projects"] = [{
            "id": "我的模型", "activity_id": "组装模型", "name": "拼好一台模型",
            "steps": ["动手"], "minutes_per_step": 10,
        }]
        tick_mod.tick(self.store, now=at(8, 30), templates=tpl)
        tick_mod.tick(self.store, now=at(8, 41), templates=tpl)
        hobby = json.loads((Path(self.tmp.name) / "hobbies.json").read_text(encoding="utf-8"))
        self.assertEqual(1, hobby["projects"]["我的模型"]["step"])
        pkg = Path(__file__).resolve().parents[1] / "templates" / "persona"
        plugin_dir = Path(self.tmp.name) / "plugin"
        snap = template_edit.snapshot(plugin_dir, pkg)
        body = snap["files"]["body"]["data"]
        body["schedule"]["items"] = tpl["body"]["schedule"]["items"]
        project = tpl["hobbies"]["projects"][0]
        template_edit.apply(plugin_dir, pkg, edits={"body": body})
        hobbies = snap["files"]["hobbies"]["data"]
        hobbies["projects"].append(project)
        result = template_edit.apply(plugin_dir, pkg, edits={"hobbies": hobbies})
        self.assertIn("hobbies", result["saved"])


if __name__ == "__main__":
    unittest.main()
