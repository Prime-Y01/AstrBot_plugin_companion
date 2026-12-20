# -*- coding: utf-8 -*-
"""Template-driven relation tests: promises, time parsing, keeping/breaking them,
cancellation, sulking and making up."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from datetime import datetime
from pathlib import Path

from engine import relation, template
from engine.store import Store

ROOT = Path(__file__).resolve().parents[1]
PACKED = ROOT / "templates" / "persona"

SPEC = {
    "promise": {"match": ["明天带你去", "周末一起"], "default_hours": 24, "max_open": 2},
    "broken": {"mood_delta": -0.1, "emotion": {"委屈": 0.3}, "same_target_hours": 72},
    "sulk": {"max_rounds": 2},
    "makeup": {"match": ["对不起", "是我不好"], "cooldown_min": 10},
    "disagree": {"enabled": True, "probability": 0.25, "topics": []},
}
TPL = {"relation": SPEC}
T0 = 1700000000


def _local(year, month, day, hour=0, minute=0, second=0):
    """Local-timezone timestamp, matching the parser's default timezone."""
    return datetime(year, month, day, hour, minute, second).timestamp()


def _dt(value):
    return datetime.fromtimestamp(value)


class RelationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="companion_rel_"))
        self.store = Store(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _read(self):
        return json.loads((self.tmp / "relation.json").read_text(encoding="utf-8"))

    def _due(self):
        return relation.open_promises(self.store)[0]["due"]

    # -- recording / basic lifecycle -------------------------------------

    def test_promise_recorded(self):
        out = relation.observe(self.store, "明天带你去吃面", now=T0, templates=TPL)
        self.assertTrue(out["promise"])
        self.assertEqual(1, len(relation.open_promises(self.store)))
        item = relation.open_promises(self.store)[0]
        self.assertEqual("open", item["status"])
        self.assertFalse(item["done"])
        self.assertTrue(item["id"])
        self.assertEqual(out["promise_id"], item["id"])
        self.assertGreater(item["due"], T0)

    def test_no_cue_no_promise(self):
        relation.observe(self.store, "今天天气不错", now=T0, templates=TPL)
        self.assertEqual([], relation.open_promises(self.store))

    def test_max_open_respected(self):
        relation.observe(self.store, "明天带你去", now=T0, templates=TPL)
        relation.observe(self.store, "周末一起", now=T0 + 1, templates=TPL)
        relation.observe(self.store, "明天带你去", now=T0 + 2, templates=TPL)
        self.assertEqual(2, len(relation.open_promises(self.store)))

    def test_broken_after_due(self):
        relation.observe(self.store, "明天带你去", now=T0, templates=TPL)
        due = self._due()
        self.assertEqual([], relation.check_broken(self.store, now=due - 1, templates=TPL))
        broke = relation.check_broken(self.store, now=due + 1, templates=TPL)
        self.assertEqual(1, len(broke))
        self.assertEqual([], relation.open_promises(self.store))
        item = self._read()["promises"][0]
        self.assertEqual("broken", item["status"])
        self.assertTrue(item["done"])
        self.assertIn("broken_at", item)

    def test_not_broken_before_due(self):
        relation.observe(self.store, "明天带你去", now=T0, templates=TPL)
        self.assertEqual([], relation.check_broken(self.store, now=T0 + 3600, templates=TPL))
        self.assertEqual(1, len(relation.open_promises(self.store)))

    def test_broken_lowers_mood_and_starts_sulk(self):
        self.store.write("mood.json", {"value": 0.7, "baseline": 0.62, "ts": T0})
        relation.observe(self.store, "明天带你去", now=T0, templates=TPL)
        due = self._due()
        relation.check_broken(self.store, now=due + 1, templates=TPL)
        mood = json.loads((self.tmp / "mood.json").read_text(encoding="utf-8"))
        self.assertLess(mood["value"], 0.7)
        self.assertTrue(relation.sulk_active(self.store))

    def test_broken_applies_template_emotion_and_does_not_repeat(self):
        tpl = template.load(PACKED)
        self.store.write("mood.json", {"value": 0.7, "baseline": 0.62, "ts": T0})
        relation.observe(self.store, "明天带你去吃面", now=T0, templates=tpl)
        due = self._due()
        broke = relation.check_broken(self.store, now=due + 1, templates=tpl)
        self.assertEqual(1, len(broke))
        mood = json.loads((self.tmp / "mood.json").read_text(encoding="utf-8"))
        self.assertAlmostEqual(0.62, mood["value"], places=3)
        self.assertEqual(0.62, mood["baseline"])
        emo = json.loads((self.tmp / "emotion" / "emotion.json").read_text(encoding="utf-8"))
        self.assertGreaterEqual(emo["e"]["委屈"]["i"], 0.25)
        self.assertGreaterEqual(emo["e"]["失落"]["i"], 0.15)
        # The same broken promise cannot deduct again.
        self.assertEqual([], relation.check_broken(self.store, now=due + 99999, templates=tpl))
        mood2 = json.loads((self.tmp / "mood.json").read_text(encoding="utf-8"))
        self.assertEqual(mood["value"], mood2["value"])

    def test_sulk_ends_after_max_rounds(self):
        self.store.write("mood.json", {"value": 0.7, "baseline": 0.62, "ts": T0})
        relation.observe(self.store, "明天带你去", now=T0, templates=TPL)
        due = self._due()
        relation.check_broken(self.store, now=due + 1, templates=TPL)
        self.assertEqual("sulk", relation.note_owner_message(self.store, now=due + 2, templates=TPL))
        self.assertEqual("over", relation.note_owner_message(self.store, now=due + 3, templates=TPL))
        self.assertFalse(relation.sulk_active(self.store))

    def test_apology_clears_sulk(self):
        self.store.write("mood.json", {"value": 0.7, "baseline": 0.62, "ts": T0})
        relation.observe(self.store, "明天带你去", now=T0, templates=TPL)
        due = self._due()
        relation.check_broken(self.store, now=due + 1, templates=TPL)
        out = relation.observe(self.store, "对不起", now=due + 2, templates=TPL)
        self.assertTrue(out["made_up"])
        self.assertFalse(relation.sulk_active(self.store))

    def test_no_sulk_no_makeup(self):
        out = relation.observe(self.store, "对不起", now=T0, templates=TPL)
        self.assertFalse(out["made_up"])

    def test_custom_rounds_change_behaviour(self):
        spec = json.loads(json.dumps(SPEC))
        spec["sulk"]["max_rounds"] = 1
        self.store.write("mood.json", {"value": 0.7, "baseline": 0.62, "ts": T0})
        relation.observe(self.store, "明天带你去", now=T0, templates={"relation": spec})
        due = self._due()
        relation.check_broken(self.store, now=due + 1, templates={"relation": spec})
        self.assertEqual("over", relation.note_owner_message(self.store, now=due + 2,
                                                             templates={"relation": spec}))

    # -- Chinese time parsing --------------------------------------------

    def test_explicit_clock_times(self):
        now = _local(2026, 12, 21, 9, 30)  # Monday
        cases = {
            "今天下午5点带你去": (2026, 12, 21, 17, 0, 0),
            "明天晚上8点带你去": (2026, 12, 22, 20, 0, 0),
            "后天早上7点半带你去": (2026, 12, 23, 7, 30, 0),
            "明天晚上八点半陪你": (2026, 12, 22, 20, 30, 0),
            "明天20:15带你去": (2026, 12, 22, 20, 15, 0),
            "后天中午12点带你去": (2026, 12, 23, 12, 0, 0),
        }
        for text, parts in cases.items():
            with self.subTest(text=text):
                due = relation.parse_due(text, now=now, templates=TPL)
                self.assertEqual(_local(*parts), due)
                self.assertGreaterEqual(due, now)

    def test_general_day_and_period_times(self):
        now = _local(2026, 12, 21, 9, 30)  # Monday
        self.assertEqual(_local(2026, 12, 22, 23, 59, 59),
                         relation.parse_due("明天带你去吃面", now=now, templates=TPL))
        self.assertEqual(_local(2026, 12, 21, 23, 59, 59),
                         relation.parse_due("今晚一起吃饭", now=now, templates=TPL))
        self.assertEqual(_local(2026, 12, 27, 23, 59, 59),
                         relation.parse_due("周末一起去", now=now, templates=TPL))
        self.assertEqual(_local(2026, 12, 25, 23, 59, 59),
                         relation.parse_due("周五带你去", now=now, templates=TPL))
        self.assertEqual(_local(2026, 12, 25, 15, 0, 0),
                         relation.parse_due("周五下午3点带你去", now=now, templates=TPL))
        # Day-only "tomorrow"/weekend is stored with due_source parsed.
        out = relation.observe(self.store, "周末一起去", now=now, templates=TPL)
        self.assertEqual("parsed", out["due_source"])

    def test_unparseable_time_uses_template_default_hours(self):
        now = _local(2026, 12, 21, 9, 30)
        spec = {"promise": {"match": ["下次陪你"], "default_hours": 3, "max_open": 8}}
        tpl = {"relation": spec}
        out = relation.observe(self.store, "下次陪你", now=now, templates=tpl)
        self.assertEqual(int(now + 3 * 3600), out["due"])
        self.assertEqual("default", out["due_source"])
        self.assertEqual(int(now + 3 * 3600), relation.parse_due("答应你", now=now, templates=tpl))

    def test_past_fixed_time_falls_back_not_before_now(self):
        now = _local(2026, 12, 21, 18, 0)
        self.assertIsNone(relation.parse_explicit_time("今天下午5点带你去", now))
        due = relation.parse_due("今天下午5点带你去", now=now, templates=TPL)
        self.assertEqual(int(now + SPEC["promise"]["default_hours"] * 3600), due)
        self.assertGreaterEqual(due, now)

    def test_bare_weekday_rolls_to_next_week_when_passed(self):
        # Friday 23:59:59 exactly -> same-day deadline already reached, roll a week.
        friday_late = _local(2026, 12, 25, 23, 59, 59)
        due = relation.parse_explicit_time("周五带你去", friday_late)
        self.assertIsNotNone(due)
        self.assertGreater(due, friday_late)
        self.assertEqual(4, _dt(due).weekday())  # Python: Monday=0, Friday=4
        # Late "今晚" still lands strictly after now (fallback when midnight closes).
        late = _local(2026, 12, 21, 23, 59, 59)
        due2 = relation.parse_due("今晚陪你", now=late, templates=TPL)
        self.assertGreater(due2, late)

    def test_never_earlier_than_now_samples(self):
        nows = [
            _local(2026, 12, 21, 0, 1), _local(2026, 12, 21, 9, 30),
            _local(2026, 12, 21, 23, 59, 59), _local(2026, 12, 25, 23, 59, 59),
            _local(2026, 12, 27, 23, 59, 59),
        ]
        texts = ["今天下午5点带你去", "明天早上8点带你去", "后天晚上8点带你去",
                 "今晚陪你", "明天带你去", "周末一起去", "周五带你去"]
        for now in nows:
            for text in texts:
                with self.subTest(now=now, text=text):
                    self.assertGreaterEqual(relation.parse_due(text, now=now, templates=TPL), now)

    # -- fulfilment / completion -----------------------------------------

    def test_fulfilled_before_due_never_breaks(self):
        tpl = template.load(PACKED)
        now = _local(2026, 12, 21, 9, 30)
        self.store.write("mood.json", {"value": 0.7, "baseline": 0.62, "ts": now})
        out = relation.observe(self.store, "明天带你去吃面", now=now, templates=tpl)
        self.assertTrue(out["promise"])
        due = self._due()
        result = relation.observe(self.store, "我已经带你去吃面了", now=now + 60, templates=tpl)
        self.assertEqual(1, len(result["done"]))
        self.assertEqual([], relation.open_promises(self.store))
        self.assertEqual("done", self._read()["promises"][0]["status"])
        self.assertEqual([], relation.check_broken(self.store, now=due + 1, templates=tpl))
        mood = json.loads((self.tmp / "mood.json").read_text(encoding="utf-8"))
        self.assertEqual(0.7, mood["value"])
        self.assertFalse(relation.sulk_active(self.store))
        self.assertFalse((self.tmp / "emotion" / "emotion.json").exists())

    def test_generic_and_progress_completion_words(self):
        tpl = template.load(PACKED)
        now = _local(2026, 12, 21, 9, 30)
        for index, words in enumerate(["我做到了", "已经完成了", "搞定了，没食言",
                                       "她已经把蛋糕做好了", "兑现了"]):
            with self.subTest(words=words):
                store = Store(self.tmp / ("case%d" % index))
                relation.observe(store, "明天带你去吃面", now=now, templates=tpl)
                out = relation.observe(store, words, now=now + 60, templates=tpl)
                self.assertEqual(1, len(out["done"]))
                self.assertEqual([], relation.open_promises(store))

    def test_done_removes_from_open_and_cancelled_does_not_count_as_done(self):
        relation.observe(self.store, "明天带你去", now=T0, templates=TPL)
        due = self._due()
        out = relation.observe(self.store, "我做到了", now=T0 + 60, templates=TPL)
        self.assertTrue(out["done"])
        self.assertEqual([], out["done"][1:])
        self.assertEqual([], relation.check_broken(self.store, now=due + 1, templates=TPL))

    def test_explicit_api_mark_done_cancel_and_idempotence(self):
        out = relation.observe(self.store, "明天带你去吃面", now=T0, templates=TPL)
        pid = out["promise_id"]
        closed = relation.mark_done(self.store, pid, now=T0 + 60)
        self.assertIsNotNone(closed)
        self.assertEqual("done", closed["status"])
        self.assertIsNone(relation.mark_cancelled(self.store, pid, now=T0 + 61))
        self.assertEqual([], relation.check_broken(self.store, now=T0 + 999999, templates=TPL))
        # Another promise cancelled explicitly by text; alias + legacy callable shape.
        relation.observe(self.store, "周末一起", now=T0, templates=TPL)
        self.assertIsNotNone(relation.mark_cancelled(self.store, "周末一起", now=T0 + 70))
        self.assertEqual("cancelled", relation._state(self.store)["promises"][1]["status"])
        self.assertIsNone(relation.resolve_promise(self.store, None, "cancelled", now=T0 + 80))
        with self.assertRaises(ValueError):
            relation.resolve_promise(self.store, None, "broken", now=T0 + 81)

    def test_legacy_state_is_migrated(self):
        self.store.write("relation.json", {"promises": [
            {"text": "旧的已完成", "due": T0 + 100, "done": True},
            {"text": "旧的已失约", "due": T0 + 100, "done": True, "broken_at": T0 + 50},
            {"text": "旧的还开着", "due": T0 + 100, "done": False},
        ]})
        self.assertEqual(["旧的还开着"], [item["text"] for item in relation.open_promises(self.store)])
        closed = relation.mark_done(self.store, "旧的还开着", now=T0 + 60)
        self.assertEqual("done", closed["status"])
        self.assertEqual([], relation.check_broken(self.store, now=T0 + 999, templates=TPL))

    # -- cancellation ----------------------------------------------------

    def test_cancel_is_not_broken(self):
        now = _local(2026, 12, 21, 9, 30)
        self.store.write("mood.json", {"value": 0.7, "baseline": 0.62, "ts": now})
        relation.observe(self.store, "明天带你去吃面", now=now, templates=TPL)
        due = self._due()
        out = relation.observe(self.store, "算了，不去了", now=now + 60, templates=TPL)
        self.assertEqual(1, len(out["cancelled"]))
        self.assertEqual([], out["done"])
        item = self._read()["promises"][0]
        self.assertEqual("cancelled", item["status"])
        self.assertIn("cancelled_at", item)
        self.assertEqual([], relation.check_broken(self.store, now=due + 1, templates=TPL))
        self.assertEqual([], relation.open_promises(self.store))
        self.assertEqual([], self._read()["broken"])
        self.assertFalse(relation.sulk_active(self.store))
        mood = json.loads((self.tmp / "mood.json").read_text(encoding="utf-8"))
        self.assertEqual(0.7, mood["value"])

    def test_cancel_sentence_does_not_create_a_new_promise(self):
        relation.observe(self.store, "明天带你去吃面", now=T0, templates=TPL)
        out = relation.observe(self.store, "明天带你去吃面的事取消吧", now=T0 + 60, templates=TPL)
        self.assertEqual(1, len(out["cancelled"]))
        self.assertEqual("", out["promise"])
        self.assertEqual(1, len(self._read()["promises"]))
        self.assertEqual([], relation.open_promises(self.store))

    def test_cancellation_frees_max_open_slot(self):
        spec = json.loads(json.dumps(SPEC))
        spec["promise"]["max_open"] = 1
        tpl = {"relation": spec}
        relation.observe(self.store, "明天带你去", now=T0, templates=tpl)
        relation.observe(self.store, "不用了", now=T0 + 10, templates=tpl)
        out = relation.observe(self.store, "明天带你去", now=T0 + 20, templates=tpl)
        self.assertTrue(out["promise"])
        self.assertEqual(1, len(relation.open_promises(self.store)))

    # -- keyword precision / no false fulfilment -------------------------

    def test_ordinary_message_does_not_fulfil_or_cancel(self):
        relation.observe(self.store, "明天带你去吃面", now=T0, templates=TPL)
        for text in ("今天天气不错", "我吃完饭了", "刚才喝了很多水"):
            with self.subTest(text=text):
                out = relation.observe(self.store, text, now=T0 + 10, templates=TPL)
                self.assertEqual([], out["done"])
                self.assertEqual([], out["cancelled"])
                self.assertEqual(1, len(relation.open_promises(self.store)))

    def test_new_promise_is_not_treated_as_fulfilment(self):
        spec = json.loads(json.dumps(SPEC))
        spec["promise"]["max_open"] = 8
        tpl = {"relation": spec}
        relation.observe(self.store, "明天带你去吃面", now=T0, templates=tpl)
        for offset, text in enumerate(("后天带你去吃面", "我答应你明天带你去", "明天一定带你去")):
            with self.subTest(text=text):
                out = relation.observe(self.store, text, now=T0 + 10 + offset, templates=tpl)
                self.assertEqual([], out["done"])
                self.assertTrue(out["promise"])
        self.assertEqual(4, len(relation.open_promises(self.store)))
        self.assertTrue(all(item["status"] == "open" for item in self._read()["promises"]))

    def test_negated_or_future_completion_does_not_close(self):
        for index, text in enumerate(("还没做完", "没做到", "没有完成", "我没去过",
                                      "我明天一定做到", "明天我会做完的")):
            with self.subTest(text=text):
                store = Store(self.tmp / ("neg%d" % index))
                relation.observe(store, "明天带你去吃面", now=T0, templates=TPL)
                out = relation.observe(store, text, now=T0 + 60, templates=TPL)
                self.assertEqual([], out["done"])
                self.assertEqual(1, len(relation.open_promises(store)))

    def test_same_message_cannot_fulfil_its_own_new_promise(self):
        out = relation.observe(self.store, "明天带你去吃面，做好了叫你", now=T0, templates=TPL)
        self.assertTrue(out["promise"])
        self.assertEqual([], out["done"])
        self.assertEqual(1, len(relation.open_promises(self.store)))
        self.assertEqual("open", self._read()["promises"][0]["status"])

    def test_plain_apology_is_not_a_promise_or_fulfilment(self):
        out = relation.observe(self.store, "对不起", now=T0, templates=TPL)
        self.assertEqual("", out["promise"])
        self.assertEqual([], out["done"])

    # -- after a broken promise: new promise / make-up logic ------------

    def test_new_promise_after_broken_keeps_sulk_and_is_open(self):
        tpl = template.load(PACKED)
        now = _local(2026, 12, 21, 9, 30)
        relation.observe(self.store, "明天带你去吃面", now=now, templates=tpl)
        due = self._due()
        relation.check_broken(self.store, now=due + 1, templates=tpl)
        self.assertTrue(relation.sulk_active(self.store))
        out = relation.observe(self.store, "明天带你去吃面", now=due + 60, templates=tpl)
        self.assertTrue(out["promise"])
        self.assertFalse(out["made_up"])
        self.assertTrue(relation.sulk_active(self.store))
        promises = self._read()["promises"]
        self.assertEqual("broken", promises[0]["status"])
        self.assertEqual("open", promises[1]["status"])
        self.assertGreater(promises[1]["due"], due + 60)
        # The fresh promise has not broken yet.
        self.assertEqual([], relation.check_broken(self.store, now=due + 120, templates=tpl))
        self.assertEqual(1, len(self._read()["broken"]))

    def test_apology_after_broken_can_also_record_new_promise(self):
        tpl = template.load(PACKED)
        now = _local(2026, 12, 21, 9, 30)
        self.store.write("mood.json", {"value": 0.7, "baseline": 0.62, "ts": now})
        relation.observe(self.store, "明天带你去吃面", now=now, templates=tpl)
        due = self._due()
        relation.check_broken(self.store, now=due + 1, templates=tpl)
        out = relation.observe(self.store, "对不起，明天带你去", now=due + 60, templates=tpl)
        self.assertTrue(out["made_up"])
        self.assertTrue(out["promise"])
        self.assertFalse(relation.sulk_active(self.store))
        statuses = [item["status"] for item in self._read()["promises"]]
        self.assertEqual(["broken", "open"], statuses)
        self.assertEqual([], relation.check_broken(self.store, now=due + 120, templates=tpl))


if __name__ == "__main__":
    unittest.main()
