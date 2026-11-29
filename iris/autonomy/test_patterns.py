"""The seeded rules should validate and explain the expected Iris events."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "common" / "autonomy"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from build_patterns import rules
from ranker import Ranker, validate_pattern
from sense import parse_line


class IrisPatternsTest(unittest.TestCase):
    def test_rules_validate_and_explain_link_change(self):
        patterns = rules()
        for pattern in patterns:
            validate_pattern(pattern, [])
        ranker = Ranker(patterns)
        line = parse_line(f"NOOBIA P40 iris_usb link_down id=iris-{'a' * 32} | USB closed")
        result = ranker.process([line], 1.0)
        self.assertEqual(result["messages"], ["Iris's USB link to Neo went down."])

    def test_routine_status_is_explicitly_ignored(self):
        ranker = Ranker(rules())
        line = parse_line(f"NOOBIA P0 iris_neo status_sample id=iris-{'b' * 32} | ok")
        self.assertTrue(ranker.is_ignored(line))


if __name__ == "__main__":
    unittest.main()
