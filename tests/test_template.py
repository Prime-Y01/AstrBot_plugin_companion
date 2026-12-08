# -*- coding: utf-8 -*-
"""Persona template tests: defaults, fallbacks, no gender assumptions."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from engine import template

ROOT = Path(__file__).resolve().parents[1]
PACKED = ROOT / "templates" / "persona"


class TemplateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="companion_tpl_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_packaged_templates_load(self):
        data = template.load(PACKED)
        self.assertEqual([], data["_warnings"])
        for name in template.FILES:
            self.assertIn(name, data)
        self.assertTrue(data["example"]["name"])

    def test_missing_dir_falls_back_to_defaults(self):
        data = template.load(self.tmp / "nope")
        self.assertEqual("TA", data["example"]["name"])
        self.assertEqual("TA", data["example"]["pronoun"])
        self.assertEqual("", data["example"]["gender"])
        self.assertFalse(data["body"]["cycle"]["enabled"])
        self.assertFalse(data["proactive"]["enabled"])

    def test_none_dir_falls_back_to_defaults(self):
        data = template.load(None)
        self.assertEqual("TA", data["example"]["name"])

    def test_broken_json_is_reported_not_raised(self):
        (self.tmp / "example.json").write_text("{ not json", encoding="utf-8")
        data = template.load(self.tmp)
        self.assertTrue(data["_warnings"])
        self.assertEqual("TA", data["example"]["name"])  # fell back

    def test_notes_are_ignored(self):
        payload = {"_note": "doc", "name": "阿岑", "_gender_note": "x"}
        (self.tmp / "example.json").write_text(
            json.dumps(payload, ensure_ascii=False), encoding="utf-8"
        )
        data = template.load(self.tmp)
        self.assertEqual("阿岑", data["example"]["name"])
        self.assertNotIn("_note", data["example"])

    def test_partial_file_keeps_other_defaults(self):
        (self.tmp / "body.json").write_text(
            json.dumps({"energy": {"decay_per_hour": 0.1}}), encoding="utf-8"
        )
        data = template.load(self.tmp)
        self.assertEqual(0.1, data["body"]["energy"]["decay_per_hour"])
        self.assertEqual(0.75, data["body"]["energy"]["start"])  # default kept

    def test_name_precedence(self):
        data = {"example": {"name": "模板名"}}
        self.assertEqual("新键", template.resolve_name({"persona_name": "新键"}, data))
        self.assertEqual("新键", template.resolve_name(
            {"persona_name": "新键", "her_name": "旧键"}, data))
        self.assertEqual("旧键", template.resolve_name({"her_name": "旧键"}, data))
        self.assertEqual("模板名", template.resolve_name({}, data))
        self.assertEqual("TA", template.resolve_name({}, {"example": {}}))

    def test_pronoun_and_gender_defaults_are_neutral(self):
        data = template.load(PACKED)
        self.assertEqual("TA", template.pronoun(data))
        self.assertEqual("", template.gender(data))

    def test_cycle_is_off_by_default(self):
        data = template.load(PACKED)
        self.assertFalse(template.cycle_enabled(data))

    def test_pronoun_is_free_form(self):
        (self.tmp / "example.json").write_text(
            json.dumps({"pronoun": "他"}), encoding="utf-8"
        )
        data = template.load(self.tmp)
        self.assertEqual("他", template.pronoun(data))


if __name__ == "__main__":
    unittest.main()
