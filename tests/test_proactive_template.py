# -*- coding: utf-8 -*-
"""Proactive template tests: switch, cap, quiet hours, score, topic window."""

from __future__ import annotations

import json
import shutil
import tempfile
import unittest
from pathlib import Path

from engine.proactive import Proactive
from engine.store import Store

T0 = 1700000000  # 2023-11-14 22:13 UTC


def spec(**over):
    base = {
        "enabled": True,
        "daily_cap": 1,
        "quiet_hours": ["23:30", "08:00"],
        "min_score": 0.0,
        "same_topic_hours": 0,
    }
    base.update(over)
    return {"proactive": base}


class ProactiveTemplateTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="companion_pro_"))
        self.store = Store(self.tmp)
        self.noon = 1700049600  # 2023-11-15 12:00 UTC，避开默认安静时段

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _pro(self, templates, provider, **kwargs):
        return Proactive.from_templates(templates, store=self.store,
                                        loops_provider=provider, **kwargs)

    def test_disabled_by_default(self):
        pro = self._pro({"proactive": {}}, lambda now: [{"text": "在吗"}])
        self.assertIsNone(pro.evaluate(now=self.noon))
        self.assertEqual("disabled", pro.last_blocked)

    def test_enabled_picks_candidate(self):
        pro = self._pro(spec(), lambda now: [{"text": "在吗", "reason": "想他"}])
        hit = pro.evaluate(now=self.noon)
        self.assertIsNotNone(hit)
        self.assertEqual("在吗", hit["text"])

    def test_daily_cap_from_template(self):
        pro = self._pro(spec(daily_cap=1),
                        lambda now: [{"text": "第一条", "reason": "a"},
                                     {"text": "第二条", "reason": "b"}])
        first = pro.evaluate(now=self.noon)
        pro.mark_sent(now=self.noon)
        self.assertIsNotNone(first)
        self.assertIsNone(pro.evaluate(now=self.noon + 60))
        self.assertEqual("daily_cap", pro.last_blocked)

    def test_quiet_hours_from_template(self):
        pro = self._pro(spec(quiet_hours=["00:00", "23:59"]),
                        lambda now: [{"text": "在吗"}])
        self.assertIsNone(pro.evaluate(now=self.noon))
        self.assertEqual("quiet", pro.last_blocked)

    def test_min_score_filters(self):
        pro = self._pro(spec(min_score=0.6),
                        lambda now: [{"text": "低分", "reason": "a", "score": 0.3},
                                     {"text": "高分", "reason": "b", "score": 0.9}])
        hit = pro.evaluate(now=self.noon)
        self.assertEqual("高分", hit["text"])

    def test_same_topic_window(self):
        pro = self._pro(spec(same_topic_hours=24),
                        lambda now: [{"text": "面馆开了", "reason": "面馆", "topic": "面馆"}])
        first = pro.evaluate(now=self.noon)
        pro.mark_sent(now=self.noon)
        self.assertIsNotNone(first)
        pro2 = self._pro(spec(same_topic_hours=24, daily_cap=5),
                         lambda now: [{"text": "面馆又开了", "reason": "面馆2", "topic": "面馆"}])
        self.assertIsNone(pro2.evaluate(now=self.noon + 3600))

    def test_topic_allowed_after_window(self):
        pro = self._pro(spec(same_topic_hours=1, daily_cap=5),
                        lambda now: [{"text": "面馆开了", "reason": "面馆", "topic": "面馆"}])
        pro.evaluate(now=self.noon)
        pro.mark_sent(now=self.noon)
        pro2 = self._pro(spec(same_topic_hours=1, daily_cap=5),
                         lambda now: [{"text": "面馆又开了", "reason": "面馆2", "topic": "面馆"}])
        self.assertIsNotNone(pro2.evaluate(now=self.noon + 2 * 3600))

    def test_mark_sent_is_required_to_spend_quota(self):
        pro = self._pro(spec(daily_cap=1), lambda now: [{"text": "在吗", "reason": "a"}])
        self.assertIsNotNone(pro.evaluate(now=self.noon))
        self.assertIsNone(pro.evaluate(now=self.noon + 60))  # pending 挡住同一由头
        self.assertEqual("no_anchor", pro.last_blocked)


if __name__ == "__main__":
    unittest.main()
