# -*- coding: utf-8 -*-
"""Configurable mood decay / chat deltas and configurable state-hint wording."""

from __future__ import annotations

import copy
import json
import shutil
import tempfile
import unittest
from pathlib import Path

from engine import inject, template, template_edit
from engine.chat import on_message
from engine.seed import seed
from engine.store import Store
from engine.tick import tick

ROOT = Path(__file__).resolve().parents[1]
PACKED = ROOT / "templates" / "persona"
T0 = 1700000000
QUIET = {"emotion": False, "body": False, "relation": False, "growth": False}

POSITIVE_WORDS = ["喜欢", "想你", "爱你", "抱", "亲", "乖", "可爱", "辛苦", "谢谢", "夸", "好棒", "开心"]
NEGATIVE_WORDS = ["累", "烦", "难过", "生气", "委屈", "对不起", "讨厌", "滚"]
ENERGY_TIERS = [(0.7, "精神不错"), (0.45, "还行"), (0.25, "有点累"), (0.0, "很累")]
MOOD_TIERS = [(0.7, "心情不错"), (0.5, "心情平常"), (0.3, "有点低落"), (0.0, "心情很差")]


def packed():
    data = template.load(PACKED)
    assert data["_warnings"] == []
    return copy.deepcopy(data)


class MoodConfigBase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="companion_mood_"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)


class MoodDefaultsTests(MoodConfigBase):
    def test_packaged_defaults_match_legacy_hard_coded_values(self):
        data = template.load(PACKED)
        self.assertEqual([], data["_warnings"])
        self.assertEqual(template.DEFAULTS["emotion"]["mood"], data["emotion"]["mood"])
        self.assertEqual(template.DEFAULTS["emotion"]["mood_hint"], data["emotion"]["mood_hint"])
        self.assertEqual(template.DEFAULTS["body"]["energy_hint"], data["body"]["energy_hint"])
        mood = data["emotion"]["mood"]
        self.assertEqual(0.62, mood["baseline"])
        self.assertEqual(2.0, mood["half_life_hours"])
        self.assertEqual(0.02, mood["positive_delta"])
        self.assertEqual(-0.01, mood["negative_delta"])
        self.assertEqual(0.004, mood["neutral_delta"])
        self.assertEqual(POSITIVE_WORDS, mood["positive_words"])
        self.assertEqual(NEGATIVE_WORDS, mood["negative_words"])
        self.assertEqual(ENERGY_TIERS, template.hint_tiers(data, "body", "energy_hint"))
        self.assertEqual(MOOD_TIERS, template.hint_tiers(data, "emotion", "mood_hint"))
        self.assertEqual(MOOD_TIERS, template.hint_tiers(None, "emotion", "mood_hint"))

    def test_old_user_files_without_new_keys_get_defaults(self):
        (self.tmp / "emotion.json").write_text(
            json.dumps({"half_life_min": 30}, ensure_ascii=False), encoding="utf-8")
        (self.tmp / "body.json").write_text(
            json.dumps({"energy": {"start": 0.5}}, ensure_ascii=False), encoding="utf-8")
        data = template.load(self.tmp)
        self.assertEqual(0.62, data["emotion"]["mood"]["baseline"])
        self.assertEqual(2.0, data["emotion"]["mood"]["half_life_hours"])
        self.assertEqual(POSITIVE_WORDS, data["emotion"]["mood"]["positive_words"])
        self.assertEqual(MOOD_TIERS, template.hint_tiers(data, "emotion", "mood_hint"))
        self.assertEqual(ENERGY_TIERS, template.hint_tiers(data, "body", "energy_hint"))
        self.assertEqual(0.5, data["body"]["energy"]["start"])

    def test_bad_mood_values_fall_back_to_defaults(self):
        bad = {"emotion": {"mood": {
            "baseline": "oops",
            "half_life_hours": 0,
            "positive_delta": None,
            "negative_delta": float("nan"),
            "neutral_delta": True,
            "positive_words": "不是列表",
            "negative_words": ["加班", "  ", 3],
        }}}
        cfg = template.mood_config(bad)
        self.assertEqual(0.62, cfg["baseline"])
        self.assertEqual(2.0, cfg["half_life_hours"])
        self.assertEqual(0.02, cfg["positive_delta"])
        self.assertEqual(-0.01, cfg["negative_delta"])
        self.assertEqual(0.004, cfg["neutral_delta"])
        self.assertEqual(POSITIVE_WORDS, cfg["positive_words"])
        self.assertEqual(["加班"], cfg["negative_words"])

    def test_custom_words_can_be_empty_and_hint_tiers_are_sorted(self):
        cfg = template.mood_config({"emotion": {"mood": {
            "baseline": 1.5, "positive_words": [], "negative_words": ["加班"]}}})
        self.assertEqual(1.0, cfg["baseline"])
        self.assertEqual([], cfg["positive_words"])
        self.assertEqual(["加班"], cfg["negative_words"])
        tpl = {
            "body": {"energy_hint": {"tiers": [
                {"threshold": 0.2, "word": "低"}, {"threshold": 0.8, "word": "高"}]}},
            "emotion": {"mood_hint": {"tiers": []}},
        }
        self.assertEqual([(0.8, "高"), (0.2, "低")],
                         template.hint_tiers(tpl, "body", "energy_hint"))
        self.assertEqual(MOOD_TIERS, template.hint_tiers(tpl, "emotion", "mood_hint"))


class TickMoodDecayTests(MoodConfigBase):
    def test_default_decay_matches_legacy_formula(self):
        store = Store(self.tmp)
        store.write("mood.json", {"value": 0.72, "baseline": 0.62, "ts": T0})
        tick(store, now=T0 + 7200)
        mood = store.read("mood.json")
        self.assertAlmostEqual(0.67, mood["value"], places=4)
        self.assertEqual(0.62, mood["baseline"])
        self.assertEqual(int(T0 + 7200), mood["ts"])

    def test_custom_baseline_and_half_life_are_used(self):
        store = Store(self.tmp)
        tpl = packed()
        tpl["emotion"]["mood"]["baseline"] = 0.5
        tpl["emotion"]["mood"]["half_life_hours"] = 1.0
        store.write("mood.json", {"value": 0.7, "baseline": 0.62, "ts": T0})
        tick(store, now=T0 + 3600, templates=tpl,
             modules={"emotion": True, "body": False, "relation": False, "hobbies": False})
        mood = store.read("mood.json")
        self.assertAlmostEqual(0.6, mood["value"], places=4)
        self.assertEqual(0.5, mood["baseline"])
        self.assertEqual(int(T0 + 3600), mood["ts"])

    def test_custom_baseline_can_pull_low_mood_up(self):
        store = Store(self.tmp)
        tpl = packed()
        tpl["emotion"]["mood"]["baseline"] = 0.7
        tpl["emotion"]["mood"]["half_life_hours"] = 0.5
        store.write("mood.json", {"value": 0.3, "ts": T0})
        tick(store, now=T0 + 1800, templates=tpl,
             modules={"emotion": True, "body": False, "relation": False, "hobbies": False})
        self.assertAlmostEqual(0.5, store.read("mood.json")["value"], places=4)
        self.assertEqual(0.7, store.read("mood.json")["baseline"])

    def test_bad_half_life_falls_back_to_default_two_hours(self):
        store = Store(self.tmp)
        tpl = packed()
        tpl["emotion"]["mood"]["half_life_hours"] = -3
        store.write("mood.json", {"value": 0.72, "ts": T0})
        tick(store, now=T0 + 7200, templates=tpl,
             modules={"emotion": True, "body": False, "relation": False, "hobbies": False})
        self.assertAlmostEqual(0.67, store.read("mood.json")["value"], places=4)


class ChatMoodTests(MoodConfigBase):
    def setUp(self):
        super().setUp()
        self.store = seed(self.tmp, demo=True)

    def _reset_mood(self, value=0.5):
        self.store.write("mood.json", {"value": value, "baseline": 0.62, "ts": T0})

    def _say(self, text, templates=None):
        return on_message(self.store, text, now=T0 + 1, remember=False, growth=False,
                          templates=templates, modules=dict(QUIET))

    def _custom(self):
        tpl = packed()
        tpl["emotion"]["mood"].update({
            "baseline": 0.4,
            "positive_delta": 0.1,
            "negative_delta": -0.05,
            "neutral_delta": 0.001,
            "positive_words": ["贴贴"],
            "negative_words": ["加班"],
        })
        return tpl

    def test_default_words_and_deltas_unchanged(self):
        self._reset_mood()
        result = self._say("我最喜欢你了")
        self.assertTrue(result["positive"])
        self.assertFalse(result["negative"])
        self.assertAlmostEqual(0.52, self.store.read("mood.json")["value"], places=4)
        self.assertEqual(0.62, self.store.read("mood.json")["baseline"])

        self._reset_mood()
        result = self._say("今天好累")
        self.assertFalse(result["positive"])
        self.assertTrue(result["negative"])
        self.assertAlmostEqual(0.49, self.store.read("mood.json")["value"], places=4)

        self._reset_mood()
        result = self._say("今天天气不错")
        self.assertFalse(result["positive"])
        self.assertFalse(result["negative"])
        self.assertAlmostEqual(0.504, self.store.read("mood.json")["value"], places=4)

    def test_custom_words_and_deltas_take_effect(self):
        tpl = self._custom()
        self._reset_mood()
        result = self._say("抱抱贴贴", tpl)
        self.assertTrue(result["positive"])
        self.assertFalse(result["negative"])
        self.assertAlmostEqual(0.6, self.store.read("mood.json")["value"], places=4)
        self.assertEqual(0.4, self.store.read("mood.json")["baseline"])

        self._reset_mood()
        result = self._say("又要加班", tpl)
        self.assertFalse(result["positive"])
        self.assertTrue(result["negative"])
        self.assertAlmostEqual(0.45, self.store.read("mood.json")["value"], places=4)

        # Old hard-coded words must no longer count once the template replaces them.
        self._reset_mood()
        result = self._say("今天很开心", tpl)
        self.assertFalse(result["positive"])
        self.assertFalse(result["negative"])
        self.assertAlmostEqual(0.501, self.store.read("mood.json")["value"], places=4)

    def test_missing_mood_value_falls_back_to_configured_baseline(self):
        tpl = self._custom()
        self.store.write("mood.json", {})
        result = self._say("贴贴", tpl)
        self.assertTrue(result["positive"])
        mood = self.store.read("mood.json")
        self.assertAlmostEqual(0.5, mood["value"], places=4)
        self.assertEqual(0.4, mood["baseline"])

    def test_empty_word_lists_mean_no_hits(self):
        tpl = packed()
        tpl["emotion"]["mood"]["positive_words"] = []
        tpl["emotion"]["mood"]["negative_words"] = []
        self._reset_mood()
        result = self._say("喜欢又累", tpl)
        self.assertFalse(result["positive"])
        self.assertFalse(result["negative"])
        self.assertAlmostEqual(0.504, self.store.read("mood.json")["value"], places=4)


class StateHintTests(MoodConfigBase):
    def setUp(self):
        super().setUp()
        self.store = Store(self.tmp)
        self.store.write("rhythm/state.json", {"activity": {"id": "study", "label": "看书"}})
        self.store.write("rhythm/body.json", {"energy": 0.3, "updated_at": T0})
        self.store.write("mood.json", {"value": 0.55, "ts": T0})
        self.store.write("emotion/emotion.json", {"e": {}})

    def _tpl(self):
        tpl = packed()
        tpl["body"]["energy_hint"]["tiers"] = [
            {"threshold": 0.2, "word": "电量告急"},
            {"threshold": 0.9, "word": "元气满满"},
        ]
        tpl["emotion"]["mood_hint"]["tiers"] = [
            {"threshold": 0.1, "word": "蔫蔫的"},
            {"threshold": 0.5, "word": "美滋滋"},
        ]
        return tpl

    def test_default_hint_style_is_unchanged(self):
        hint = inject.state_hint(self.store, modules={}, now=T0)
        self.assertEqual("（角色此刻的状态，仅供参考：看书；有点累；心情平常。）", hint)
        self.assertEqual(hint, inject.state_hint(self.store, modules={}, now=T0, templates=packed()))

    def test_custom_tiers_are_used_sorted_and_without_numbers(self):
        hint = inject.state_hint(self.store, modules={}, now=T0, templates=self._tpl())
        self.assertIn("电量告急", hint)
        self.assertNotIn("元气满满", hint)
        self.assertIn("美滋滋", hint)
        self.assertNotIn("蔫蔫的", hint)
        self.assertNotIn("有点累", hint)
        self.assertNotIn("心情平常", hint)
        for digit in "0123456789%":
            self.assertNotIn(digit, hint)

    def test_custom_high_buckets_used_when_value_crosses_threshold(self):
        self.store.write("rhythm/body.json", {"energy": 0.95, "updated_at": T0})
        self.store.write("mood.json", {"value": 0.95, "ts": T0})
        hint = inject.state_hint(self.store, modules={}, now=T0, templates=self._tpl())
        self.assertIn("元气满满", hint)
        self.assertIn("美滋滋", hint)
        self.assertNotIn("电量告急", hint)
        self.assertNotIn("蔫蔫的", hint)

    def test_disabled_modules_hide_custom_hints(self):
        hint = inject.state_hint(
            self.store, modules={"body": False, "emotion": False, "relation": False},
            now=T0, templates=self._tpl())
        self.assertEqual("（角色此刻的状态，仅供参考：看书。）", hint)
        for word in ("电量告急", "元气满满", "美滋滋", "蔫蔫的", "心情", "累"):
            self.assertNotIn(word, hint)

        body_only = inject.state_hint(
            self.store, modules={"body": True, "emotion": False, "relation": False},
            now=T0, templates=self._tpl())
        self.assertIn("电量告急", body_only)
        self.assertNotIn("美滋滋", body_only)
        self.assertNotIn("心情", body_only)

        emotion_only = inject.state_hint(
            self.store, modules={"body": False, "emotion": True, "relation": False},
            now=T0, templates=self._tpl())
        self.assertIn("美滋滋", emotion_only)
        self.assertNotIn("电量告急", emotion_only)

    def test_empty_tiers_fall_back_to_default_wording(self):
        tpl = packed()
        tpl["body"]["energy_hint"]["tiers"] = []
        tpl["emotion"]["mood_hint"]["tiers"] = []
        hint = inject.state_hint(self.store, modules={}, now=T0, templates=tpl)
        self.assertIn("有点累", hint)
        self.assertIn("心情平常", hint)


class TemplateRoundTripTests(MoodConfigBase):
    def test_new_fields_save_hot_load_and_drive_tick_and_hint(self):
        plugin_dir = self.tmp / "plugin"
        plugin_dir.mkdir()
        state = Store(self.tmp / "state")
        state.write("mood.json", {"value": 0.7, "baseline": 0.62, "ts": T0})
        state.write("rhythm/state.json", {"activity": {"id": "study", "label": "看书"}})
        state.write("rhythm/body.json", {"energy": 0.3, "updated_at": T0})
        state.write("emotion/emotion.json", {"e": {}})

        snap = template_edit.snapshot(plugin_dir, PACKED)
        emotion = snap["files"]["emotion"]["data"]
        emotion["mood"].update({
            "baseline": 0.5,
            "half_life_hours": 1.0,
            "positive_delta": 0.07,
            "negative_delta": -0.03,
            "neutral_delta": 0.0,
            "positive_words": ["好耶"],
            "negative_words": ["坏耶"],
        })
        emotion["mood_hint"]["tiers"] = [
            {"threshold": 0.0, "word": "熄火"},
            {"threshold": 0.6, "word": "亮起来"},
        ]
        body = snap["files"]["body"]["data"]
        body["energy_hint"]["tiers"] = [
            {"threshold": 0.9, "word": "满电"},
            {"threshold": 0.0, "word": "空电"},
        ]
        template_edit.apply(plugin_dir, PACKED, edits={"emotion": emotion, "body": body})

        loaded = template.load(plugin_dir / "persona")
        self.assertEqual(0.5, loaded["emotion"]["mood"]["baseline"])
        self.assertEqual(["好耶"], loaded["emotion"]["mood"]["positive_words"])

        result = on_message(state, "好耶", now=T0 + 1, remember=False, growth=False,
                            templates=loaded, modules=dict(QUIET))
        self.assertTrue(result["positive"])
        self.assertAlmostEqual(0.77, state.read("mood.json")["value"], places=4)
        self.assertEqual(0.5, state.read("mood.json")["baseline"])

        tick(state, now=T0 + 3601, templates=loaded,
             modules={"emotion": True, "body": False, "relation": False, "hobbies": False})
        self.assertAlmostEqual(0.635, state.read("mood.json")["value"], places=4)

        hint = inject.state_hint(state, modules={}, now=T0 + 3601, templates=loaded)
        self.assertIn("空电", hint)
        self.assertNotIn("满电", hint)
        self.assertIn("亮起来", hint)
        self.assertNotIn("熄火", hint)
        for digit in "0123456789%":
            self.assertNotIn(digit, hint)

    def test_typo_in_mood_block_is_rejected(self):
        plugin_dir = self.tmp / "plugin2"
        plugin_dir.mkdir()
        snap = template_edit.snapshot(plugin_dir, PACKED)
        emotion = snap["files"]["emotion"]["data"]
        emotion["mood"]["half_life_hour"] = 3
        with self.assertRaises(template_edit.InvalidTemplate):
            template_edit.apply(plugin_dir, PACKED, edits={"emotion": emotion})
        self.assertFalse((plugin_dir / "persona" / "emotion.json").exists())

    def test_packaged_json_parses_and_documents_new_fields(self):
        emotion = json.loads((PACKED / "emotion.json").read_text(encoding="utf-8"))
        body = json.loads((PACKED / "body.json").read_text(encoding="utf-8"))
        self.assertIn("mood", emotion["_note"])
        self.assertIn("half_life_hours", emotion["mood"]["_note"])
        self.assertIn("threshold", emotion["mood_hint"]["_note"])
        self.assertIn("threshold", body["energy_hint"]["_note"])


if __name__ == "__main__":
    unittest.main()
