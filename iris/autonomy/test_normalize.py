"""Offline checks for Iris relay-to-sense conversion."""

from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(ROOT / "common" / "autonomy"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from normalize import sense_line
from sense import parse_line


class NormalizeTest(unittest.TestCase):
    def test_link_event_keeps_source_id_and_priority(self):
        event_id = "iris-" + "a" * 32
        line = sense_line({"id": event_id, "source": "neo.usb",
                           "kind": "LINK_DOWN", "raw": "USB disconnected"})
        parsed = parse_line(line)
        self.assertEqual((parsed["p"], parsed["sense"], parsed["event"]),
                         (40, "iris_usb", "link_down"))
        self.assertEqual(parsed["fields"]["id"], event_id)

    def test_capture_timestamp_reaches_agent_evidence(self):
        utc = "2026-11-29T17:40:00Z"
        line = sense_line({"id": "iris-" + "e" * 32, "utc": utc,
                           "source": "iris.esp32", "kind": "mic_loudness_rise",
                           "raw": "NRP/1 0 EVENT mic_loudness_rise"})
        parsed = parse_line(line)
        self.assertEqual(parsed["fields"]["utc"], utc)
        self.assertEqual(parsed["event"], "mic_loudness_rise")

    def test_long_raw_is_bounded_but_original_id_remains(self):
        event_id = "iris-" + "b" * 32
        line = sense_line({"id": event_id, "source": "iris.esp32",
                           "kind": "MIC_RISE", "raw": "x" * 1000})
        self.assertLessEqual(len(line.encode()), 512)
        self.assertEqual(parse_line(line)["fields"]["id"], event_id)

    def test_unknown_source_rejected(self):
        with self.assertRaises(ValueError):
            sense_line({"id": "iris-" + "c" * 32, "source": "other",
                        "kind": "LOG", "raw": "text"})

    def test_routine_logs_are_explicitly_ignorable_but_failures_surface(self):
        base = {"id": "iris-" + "d" * 32, "source": "neo.neo-reverse-ssh",
                "kind": "LOG"}
        routine = parse_line(sense_line({**base, "raw": "tunnel disconnected; retrying"}))
        alert = parse_line(sense_line({**base, "raw": "tunnel failed to start"}))
        self.assertEqual((routine["p"], routine["event"]), (0, "status_sample"))
        self.assertEqual((alert["p"], alert["event"]), (20, "log_alert"))

    def test_action_feedback_can_reenter_sensory_queue(self):
        line = sense_line({"id": "iris-" + "f" * 32, "source": "iris.action",
                           "kind": "ACTION_RESULT", "raw": '{"state":"ok"}'})
        parsed = parse_line(line)
        self.assertEqual((parsed["sense"], parsed["event"]),
                         ("iris_action", "action_result"))


if __name__ == "__main__":
    unittest.main()
