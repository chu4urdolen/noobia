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

    def test_autonomy_config_endpoint(self):
        # Lynx
        lynx_cfg = server.get_autonomy_config_for_noob("lynx")
        self.assertTrue(lynx_cfg["ok"])
        self.assertIn("triggers", lynx_cfg)
        self.assertEqual(lynx_cfg["triggers"]["priority_mode"], "sum")
        self.assertEqual(lynx_cfg["triggers"]["priority_threshold"], 20)

        # Iris
        iris_cfg = server.get_autonomy_config_for_noob("iris")
        self.assertTrue(iris_cfg["ok"])
        self.assertEqual(iris_cfg["noob"], "iris")

        # Rose
        rose_cfg = server.get_autonomy_config_for_noob("rose")
        self.assertTrue(rose_cfg["ok"])
        self.assertEqual(rose_cfg["noob"], "rose")

        # Bee
        bee_cfg = server.get_autonomy_config_for_noob("bee")
        self.assertTrue(bee_cfg["ok"])
        self.assertEqual(bee_cfg["noob"], "bee")

    def test_save_autonomy_config(self):
        # Update Bee
        res = server.save_autonomy_config_for_noob("bee", {
            "window_s": 28.0,
            "max_lines": 14,
            "priority_threshold": 22,
            "priority_mode": "sum"
        })
        self.assertTrue(res["ok"])
        self.assertEqual(res["triggers"]["window_s"], 28.0)
        self.assertEqual(res["triggers"]["max_lines"], 14)
        self.assertEqual(res["triggers"]["priority_threshold"], 22)

        # Re-fetch
        fetched = server.get_autonomy_config_for_noob("bee")
        self.assertEqual(fetched["triggers"]["window_s"], 28.0)

    def test_event_priorities_endpoints(self):
        # Fetch Lynx
        data = server.get_event_priorities_for_noob("lynx")
        self.assertTrue(data["ok"])
        self.assertGreater(len(data["events"]), 10)

        # Check an event exists
        speech_ev = next((e for e in data["events"] if e["sense"] == "hearing" and e["event"] == "speech"), None)
        self.assertIsNotNone(speech_ev)
        self.assertEqual(speech_ev["priority"], 20)

        # Save custom event
        res = server.save_event_priorities_for_noob("bee", [
            {"sense": "telemetry", "event": "burst", "priority": 18, "description": "Burst of telemetry"}
        ])
        self.assertTrue(res["ok"])
        self.assertEqual(res["count"], 1)
        self.assertEqual(res["events"][0]["priority"], 18)

    def test_parse_sensory_stream_line(self):
        # Raw NOOBIA line
        raw = "15:28:19 [SENSE] NOOBIA P20 compass status.sample cardinal=North deg=322.9 mag_ut=154.6 | heading North (322.9°), flux 154.6 uT"
        parsed = server.parse_sensory_stream_line(raw)
        self.assertEqual(parsed["time"], "15:28:19")
        self.assertEqual(parsed["tag"], "SENSE")
        self.assertEqual(parsed["prio"], 20)
        self.assertEqual(parsed["sense"], "compass")
        self.assertEqual(parsed["event"], "status.sample")
        self.assertEqual(parsed["key"], "compass.status.sample")
        self.assertEqual(parsed["details"], "cardinal=North deg=322.9 mag_ut=154.6")
        self.assertEqual(parsed["description"], "heading North (322.9°), flux 154.6 uT")

        # Translated line
        trans = "15:27:08 [SENSE] [compass-status-sample] Lynx checked its compass. Heading 322."
        parsed_t = server.parse_sensory_stream_line(trans)
        self.assertEqual(parsed_t["time"], "15:27:08")
        self.assertEqual(parsed_t["sense"], "compass")
        self.assertEqual(parsed_t["description"], "Lynx checked its compass. Heading 322.")

    def test_get_sensory_stream_for_noob(self):
        res = server.get_sensory_stream_for_noob("lynx", tail=10, mode="raw")
        self.assertTrue(res["ok"])
        self.assertEqual(res["noob"], "lynx")
        self.assertIsInstance(res["lines"], list)


if __name__ == "__main__":
    unittest.main()
