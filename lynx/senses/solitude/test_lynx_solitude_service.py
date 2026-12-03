#!/usr/bin/env python3
"""Unit tests for lynx_solitude_service.py."""

from __future__ import annotations

import tempfile
import unittest
from pathlib import Path

from lynx.senses.solitude import lynx_solitude_service as sol


class SolitudeTrackerTest(unittest.TestCase):
    def test_emits_after_15_minutes_and_respects_cooldown(self):
        t0 = 1000.0
        tr = sol.SolitudeTracker(lonely_after_s=900.0, cooldown_s=900.0, start_ts=t0)
        self.assertEqual(tr.evaluate(t0 + 600), (False, 10))
        self.assertEqual(tr.evaluate(t0 + 900), (True, 15))
        # Cooldown suppresses immediate repeat
        self.assertEqual(tr.evaluate(t0 + 1200), (False, 20))
        # After cooldown elapses, emits again
        self.assertEqual(tr.evaluate(t0 + 1800), (True, 30))

    def test_social_contact_resets_timer(self):
        t0 = 1000.0
        tr = sol.SolitudeTracker(lonely_after_s=900.0, cooldown_s=900.0, start_ts=t0)
        tr.note_contact(t0 + 800)
        self.assertEqual(tr.evaluate(t0 + 1000), (False, 3))
        self.assertEqual(tr.evaluate(t0 + 1700), (True, 15))

    def test_power_saving_suppresses_emission(self):
        t0 = 1000.0
        tr = sol.SolitudeTracker(lonely_after_s=900.0, cooldown_s=900.0, start_ts=t0)
        self.assertEqual(tr.evaluate(t0 + 1000, power_saving=True), (False, 16))

    def test_scan_files_detects_chat_and_hearing(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            thought = root / "thought.txt"
            msgs = root / "messages"
            res_dir = root / "results"
            res_dir.mkdir()
            thought.write_text("Quiet.\n")
            msgs.write_text("boot\n")
            tr = sol.SolitudeTracker(lonely_after_s=900.0, cooldown_s=900.0, start_ts=1000.0)
            tr._last_thought_size = thought.stat().st_size
            tr._last_messages_size = msgs.stat().st_size
            with msgs.open("a") as f:
                f.write("NOOBIA P20 hearing speech lang=en | Hi Lynx!\n")
            tr.scan_files(1500.0, results_dir=res_dir, thought_file=thought, messages_file=msgs)
            self.assertEqual(tr.last_contact_ts, 1500.0)


if __name__ == "__main__":
    unittest.main()
