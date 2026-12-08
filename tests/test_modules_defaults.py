# -*- coding: utf-8 -*-
"""Module switch defaults: a private module must never be on by accident."""

from __future__ import annotations

import unittest

from engine import modules


class ModuleDefaultTests(unittest.TestCase):
    def test_empty_config_keeps_intimacy_off(self):
        resolved = modules.resolve({})
        self.assertFalse(resolved["intimacy"])
        for name in ("emotion", "body", "relation", "hobbies", "growth", "panel",
                     "state_inject"):
            self.assertTrue(resolved[name], f"{name} 应该默认开")

    def test_partial_config_only_sets_given_keys(self):
        resolved = modules.resolve({"emotion_enabled": False, "body_enabled": False})
        self.assertFalse(resolved["emotion"])
        self.assertFalse(resolved["body"])
        self.assertTrue(resolved["state_inject"])
        self.assertFalse(resolved["intimacy"])  # 缺键 = 关，不受其它键影响

    def test_intimacy_must_be_explicit(self):
        self.assertTrue(modules.resolve({"intimacy_enabled": True})["intimacy"])
        self.assertFalse(modules.resolve({"intimacy_enabled": False})["intimacy"])

    def test_none_config_is_safe(self):
        resolved = modules.resolve(None)
        self.assertFalse(resolved["intimacy"])
        self.assertTrue(resolved["emotion"])

    def test_truthy_strings_are_coerced(self):
        resolved = modules.resolve({"emotion_enabled": "false"})
        self.assertTrue(resolved["emotion"])  # 非空字符串按 bool 处理，保持与旧行为一致


if __name__ == "__main__":
    unittest.main()
