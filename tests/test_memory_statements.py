"""Automatic memory keeps durable statements and ignores fleeting chat."""

import unittest

from memory.hooks.statements import first_statement


class StatementFilterTests(unittest.TestCase):
    def test_fleeting_states_and_chatter_are_not_saved(self):
        for text in (
            "我也想你", "宝宝我想你了", "有点困了", "有点累不想动", "我在看复联五",
            "我在宿舍打游戏", "现在在上体育", "今天不小心睡太久了", "不懂欸没看过",
            "还没睡呢熬了一晚上",
        ):
            self.assertIsNone(first_statement(text), text)

    def test_stable_facts_preferences_and_plans_are_kept(self):
        for text in (
            "我喜欢喝美式咖啡", "我下周三要去南京出差", "我对花生过敏", "我今年25岁",
            "我养了一只橘猫", "记住我下周三要去南京出差", "我每天十点睡觉",
            "我明天要去医院复诊",
        ):
            self.assertEqual(text, first_statement(text), text)


if __name__ == "__main__":
    unittest.main()
