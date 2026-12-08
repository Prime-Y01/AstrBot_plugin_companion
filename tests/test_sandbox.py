# -*- coding: utf-8 -*-
"""Package entry for the sandbox tests.

``python -m unittest discover -s tests`` only scans this directory, so mirror
the real tests from ``sandbox/tests/`` here.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from sandbox.tests.test_config import SandboxConfigTest  # noqa: E402,F401
from sandbox.tests.test_sandbox import SandboxTest  # noqa: E402,F401


if __name__ == "__main__":
    unittest.main()
