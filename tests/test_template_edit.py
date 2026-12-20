"""The persona-template editor validates before writing and keeps backups."""

import json
import tempfile
import unittest
from pathlib import Path

from engine import template as persona_templates
from engine import template_edit

PKG = Path(__file__).resolve().parents[1] / "templates" / "persona"


class TemplateEditTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.plugin_dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_packaged_defaults_pass_validation(self):
        snap = template_edit.snapshot(self.plugin_dir, PKG)
        self.assertEqual(set(snap["files"]), set(template_edit.EDITABLE))
        self.assertIn("proactive", snap["files"])
        self.assertEqual(6, len(snap["files"]))
        self.assertTrue(all(item["source"] == "default" for item in snap["files"].values()))
        candidate = {name: item["data"] for name, item in snap["files"].items()}
        template_edit.validate_all(candidate)

    def test_save_writes_user_copy_and_hot_loads(self):
        snap = template_edit.snapshot(self.plugin_dir, PKG)
        data = snap["files"]["example"]["data"]
        data["name"] = "小满改"
        result = template_edit.apply(self.plugin_dir, PKG, edits={"example": data})
        self.assertEqual(["example"], result["saved"])
        self.assertEqual("", result["backup"])
        saved = json.loads((self.plugin_dir / "persona" / "example.json").read_text(encoding="utf-8"))
        self.assertEqual("小满改", saved["name"])
        loaded = persona_templates.load(self.plugin_dir / "persona")
        self.assertEqual("小满改", loaded["example"]["name"])

    def test_second_save_backs_up_previous_user_version_and_reset_restores(self):
        snap = template_edit.snapshot(self.plugin_dir, PKG)
        first = snap["files"]["example"]["data"]
        first["name"] = "第一版"
        template_edit.apply(self.plugin_dir, PKG, edits={"example": first})
        second = json.loads(json.dumps(first))
        second["name"] = "第二版"
        result = template_edit.apply(self.plugin_dir, PKG, edits={"example": second})
        backup = Path(result["backup"])
        self.assertTrue((backup / "example.json").is_file())
        self.assertEqual("第一版", json.loads((backup / "example.json").read_text(encoding="utf-8"))["name"])
        back = template_edit.apply(self.plugin_dir, PKG, reset=["example"])
        self.assertFalse((self.plugin_dir / "persona" / "example.json").exists())
        self.assertEqual("第二版", json.loads((Path(back["backup"]) / "example.json").read_text(encoding="utf-8"))["name"])
        snap = template_edit.snapshot(self.plugin_dir, PKG)
        self.assertEqual("default", snap["files"]["example"]["source"])

    def test_reset_without_existing_override_is_safe(self):
        result = template_edit.apply(self.plugin_dir, PKG, reset=["hobbies"])
        self.assertEqual(["hobbies"], result["reset"])
        self.assertEqual("", result["backup"])

    def test_invalid_changes_write_nothing(self):
        with self.assertRaises(template_edit.InvalidTemplate):
            template_edit.apply(self.plugin_dir, PKG, edits={"example": {"name": 22}})
        with self.assertRaises(template_edit.InvalidTemplate):
            template_edit.apply(self.plugin_dir, PKG, edits={"emotion": {"half_life_min": "很久"}})
        with self.assertRaises(template_edit.InvalidTemplate):
            template_edit.apply(self.plugin_dir, PKG, edits={"hobbies": ["不是对象"]})
        with self.assertRaises(template_edit.InvalidTemplate):
            template_edit.apply(self.plugin_dir, PKG, edits={"../evil": {}})
        with self.assertRaises(template_edit.InvalidTemplate):
            template_edit.apply(self.plugin_dir, PKG, edits={"proactive": {"enabled": "yes"}})
        with self.assertRaises(template_edit.InvalidTemplate):
            template_edit.apply(self.plugin_dir, PKG, edits={})
        self.assertFalse((self.plugin_dir / "persona").exists())

    def test_proactive_table_is_editable_and_hot_loads(self):
        snap = template_edit.snapshot(self.plugin_dir, PKG)
        data = snap["files"]["proactive"]["data"]
        data["daily_cap"] = 2
        data["quiet_hours"] = ["22:00", "07:00"]
        result = template_edit.apply(self.plugin_dir, PKG, edits={"proactive": data})
        self.assertEqual(["proactive"], result["saved"])
        loaded = persona_templates.load(self.plugin_dir / "persona")
        self.assertEqual(2, loaded["proactive"]["daily_cap"])
        self.assertEqual(["22:00", "07:00"], loaded["proactive"]["quiet_hours"])
        self.assertEqual("user", template_edit.snapshot(self.plugin_dir, PKG)["files"]["proactive"]["source"])

    def test_bad_change_does_not_touch_existing_user_files(self):
        snap = template_edit.snapshot(self.plugin_dir, PKG)
        data = snap["files"]["example"]["data"]
        data["name"] = "保留我"
        template_edit.apply(self.plugin_dir, PKG, edits={"example": data})
        before = (self.plugin_dir / "persona" / "example.json").read_bytes()
        with self.assertRaises(template_edit.InvalidTemplate):
            template_edit.apply(self.plugin_dir, PKG, edits={"example": data, "body": {"cycle": {"enabled": "yes"}}})
        self.assertEqual(before, (self.plugin_dir / "persona" / "example.json").read_bytes())
        self.assertFalse((self.plugin_dir / "body.json").exists())

    def test_notes_are_preserved_and_hidden_fields_not_required(self):
        snap = template_edit.snapshot(self.plugin_dir, PKG)
        data = snap["files"]["example"]["data"]
        self.assertIn("_note", data)
        data["pronoun"] = "他"
        template_edit.apply(self.plugin_dir, PKG, edits={"example": data})
        saved = json.loads((self.plugin_dir / "persona" / "example.json").read_text(encoding="utf-8"))
        self.assertIn("_note", saved)
        self.assertEqual("他", saved["pronoun"])


if __name__ == "__main__":
    unittest.main()
