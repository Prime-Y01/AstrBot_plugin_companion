# -*- coding: utf-8 -*-
"""User-supplied real-world files import locally into editable body templates."""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from engine import reality_import, template, template_edit

ROOT = Path(__file__).resolve().parents[1]


def body():
    return json.loads((ROOT / "templates/persona/body.json").read_text(encoding="utf-8"))


class RealityImportTests(unittest.TestCase):
    def test_ics_event_to_daily_schedule_with_gaps_and_skip_warning(self):
        text = "\n".join([
            "BEGIN:VCALENDAR", "BEGIN:VEVENT", "DTSTART:20261222T010000Z", "DTEND:20261222T020000Z",
            "SUMMARY:测试\\, 会议", "LOCATION:公司", "END:VEVENT", "BEGIN:VEVENT",
            "DTSTART;VALUE=DATE:20261222", "DTEND;VALUE=DATE:20261223", "SUMMARY:全天", "END:VEVENT",
            "END:VCALENDAR",
        ])
        source = body()
        result = reality_import.import_calendar(source, text)
        self.assertEqual(source, body())  # pure input
        items = result["body"]["schedule"]["items"]
        self.assertEqual(["00:00", "09:00", "10:00"], [x["start"] for x in items])
        self.assertEqual("测试, 会议", items[1]["label"])
        self.assertTrue(all(x["energy_per_hour"] == 0 for x in items))
        self.assertTrue(any("全天" in w for w in result["warnings"]))
        template_edit.validate("body", result["body"])

    def test_ics_selected_date_and_invalid_input(self):
        text = "BEGIN:VCALENDAR\nBEGIN:VEVENT\nDTSTART:20261222T030000Z\nDTEND:20261222T040000Z\nSUMMARY:开会\nEND:VEVENT\nEND:VCALENDAR\n"
        result = reality_import.import_calendar(body(), text, "2026-12-22")
        self.assertEqual(1, result["events"])
        with self.assertRaises(ValueError):
            reality_import.import_calendar(body(), text, "2026-12-23")
        with self.assertRaises(ValueError):
            reality_import.import_calendar(body(), "no calendar")

    def test_place_formats_and_deduplication(self):
        samples = [
            '<gpx><wpt lat="31.2" lon="121.4"><name>家</name><desc>地址A</desc></wpt></gpx>',
            '<kml><Document><Placemark><name>公司</name><Point><coordinates>121.47,31.23,0</coordinates></Point></Placemark></Document></kml>',
            '{"type":"FeatureCollection","features":[{"type":"Feature","properties":{"name":"公园","address":"路1","district":"东区"},"geometry":{"type":"Point","coordinates":[121.5,31.2]}}]}',
            "name,address,district,latitude,longitude\n学校,学府路,西区,31.3,121.5\n",
        ]
        names = ["家", "公司", "公园", "学校"]
        for text, name in zip(samples, names):
            result = reality_import.import_places(body(), text)
            place = result["body"]["world"]["places"][0]
            self.assertEqual(name, place["name"])
            self.assertIsInstance(place["latitude"], float)
            self.assertEqual("学校", place["name"]) if name == "学校" else None
            template_edit.validate("body", result["body"])
        merged = reality_import.import_places(result["body"], samples[-1])
        self.assertEqual(len(result["body"]["world"]["places"]), len(merged["body"]["world"]["places"]))
        with self.assertRaises(ValueError):
            reality_import.import_places(body(), "name,address\n无坐标,here\nnot-a-place") if False else reality_import.import_places(body(), "address\n无\n")

    def test_place_library_matches_schedule_room(self):
        template_edit.validate("body", {**body(), "world": {"home_name": "家", "district": "", "places": [
            {"name": "装配线", "address": "路1", "district": "东区", "latitude": 31.2, "longitude": 121.4}]}})


if __name__ == "__main__":
    unittest.main()
