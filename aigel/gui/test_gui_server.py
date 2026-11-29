#!/usr/bin/env python3
"""Tests for Noob Senses & Tools Manager GUI and API."""

import io
import json
import os
from pathlib import Path
import sys
import unittest
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import server  # noqa: E402


class SensesGUITest(unittest.TestCase):
    def test_pattern_match_success(self):
        pattern = {
            "id": "hearing-speech",
            "match": {"sense": "hearing", "event": "speech"},
            "template": "You heard someone say: \"{said}\"",
            "message": "You heard someone speak.",
            "regex": r"\| (?P<said>.+)$"
        }
        line = "NOOBIA P20 hearing speech lang=en | Hello from Noob!"
        res = server.test_pattern_match(pattern, line)
        self.assertTrue(res["matched"])
        self.assertEqual(res["rendered_message"], 'You heard someone say: "Hello from Noob!"')
        self.assertEqual(res["extracted_groups"]["said"], "Hello from Noob!")

    def test_pattern_match_mismatch_event(self):
        pattern = {
            "id": "touch-tap",
            "match": {"sense": "touch", "event": "tap"},
            "template": "Someone tapped your screen.",
            "message": "Someone tapped your screen."
        }
        line = "NOOBIA P20 hearing speech lang=en | Hello"
        res = server.test_pattern_match(pattern, line)
        self.assertFalse(res["matched"])
        self.assertIn("expected 'touch'", res["reason"])

    def test_scan_tools_for_lynx(self):
        tools = server.scan_tools("lynx")
        self.assertGreater(len(tools), 10)
        tool_names = [t["name"] for t in tools]
        self.assertIn("speak", tool_names)
        self.assertIn("take_photo", tool_names)
        self.assertIn("capture_air_traffic", tool_names)

        # Verify reflex mode flag
        speak_tool = next(t for t in tools if t["name"] == "speak")
        self.assertTrue(speak_tool["is_sense"])

    def test_noob_configs_populated(self):
        self.assertIn("lynx", server.NOOB_CONFIGS)
        self.assertIn("iris", server.NOOB_CONFIGS)
        self.assertIn("rose", server.NOOB_CONFIGS)
        self.assertIn("lolth", server.NOOB_CONFIGS)
        self.assertIn("nexus", server.NOOB_CONFIGS)

    def test_services_list_populated(self):
        services = server.get_services_status("nexus")
        self.assertGreaterEqual(len(services), 4)
        sids = [s["id"] for s in services]
        self.assertIn("nexus_hear", sids)
        self.assertIn("nexus_detect", sids)
        self.assertIn("aigel_intake", sids)


if __name__ == "__main__":
    unittest.main()
