"""Tests for common/autonomy/reflex/engine.py (NA-40)."""

import os
import stat
import tempfile
import unittest
from pathlib import Path

from common.autonomy.reflex.engine import ReflexEngine


class TestReflexEngine(unittest.TestCase):
    def setUp(self):
        self.tmp_dir = tempfile.TemporaryDirectory()
        self.db_path = Path(self.tmp_dir.name) / "reflexes.db"
        self.engine = ReflexEngine(self.db_path, noob_name="testlynx")

        # Create dummy script
        self.script_path = Path(self.tmp_dir.name) / "test_buzz.sh"
        self.script_path.write_text("#!/bin/sh\necho \"BUZZ: $NOOBIA_EVENT_ID $1\"\n", encoding="utf-8")
        self.script_path.chmod(self.script_path.stat().st_mode | stat.S_IEXEC)

    def tearDown(self):
        self.tmp_dir.cleanup()

    def test_add_and_execute_reflex_once(self):
        rule_id = self.engine.add_rule(r"touch\.tap", str(self.script_path), description="Buzz on tap")
        self.assertGreater(rule_id, 0)

        # Trigger on matching event
        res = self.engine.handle_event("ev-01", "NOOBIA P1 touch touch.tap | user tapped screen")
        self.assertEqual(len(res), 1)
        self.assertEqual(res[0]["exit_code"], 0)
        self.assertIn("BUZZ: ev-01", res[0]["output"])

        # Second delivery of same event_id must NOT re-execute!
        res_dup = self.engine.handle_event("ev-01", "NOOBIA P1 touch touch.tap | user tapped screen")
        self.assertEqual(len(res_dup), 0)

    def test_command_line_with_arguments_and_no_extra_args(self):
        tool = Path(self.tmp_dir.name) / "strict_tool.sh"
        tool.write_text('#!/bin/sh\n[ "$#" -eq 1 ] || exit 9\necho "$1 $NOOBIA_CAUSE $NOOBIA_EVENT"\n', encoding="utf-8")
        tool.chmod(0o755)
        self.engine.add_rule(r"touch hold", f"{tool} pulse")
        res = self.engine.handle_event("ev-a", "NOOBIA P3 touch hold | held")
        self.assertEqual(res[0]["exit_code"], 0, res)
        self.assertEqual(res[0]["output"], "pulse reflex NOOBIA P3 touch hold | held")

    def test_cooldown_quiet_and_bad_pattern(self):
        quiet = {"on": False}
        engine = ReflexEngine(self.db_path, noob_name="testlynx", cooldown_s=60, is_quiet=lambda: quiet["on"])
        engine.add_rule(r"([", str(self.script_path))  # invalid regex must not break the others
        engine.add_rule(r"shake", str(self.script_path))
        self.assertEqual(len(engine.handle_event("e1", "motion shake")), 1)
        self.assertEqual(engine.handle_event("e2", "motion shake"), [])  # cooldown
        engine.cooldown_s = 0
        quiet["on"] = True
        res = engine.handle_event("e3", "motion shake")
        self.assertIsNone(res[0]["exit_code"])
        self.assertIn("quiet", res[0]["output"])
        quiet["on"] = False
        self.assertEqual(engine.handle_event("e3", "motion shake")[0]["exit_code"], 0)

    def test_rate_cap_stops_a_loop(self):
        engine = ReflexEngine(self.db_path, noob_name="testlynx", cooldown_s=0, max_per_minute=3)
        engine.add_rule(r"echo", str(self.script_path))
        codes = [engine.handle_event(f"e{i}", "sense echo")[0]["exit_code"] for i in range(5)]
        self.assertEqual(codes, [0, 0, 0, None, None])

    def test_self_trigger_guard(self):
        self.engine.add_rule(r"buzz", str(self.script_path))
        # Event caused by reflex itself must be ignored
        res = self.engine.handle_event("ev-02", "NOOBIA P1 haptic buzz cause=reflex | reflex vibration")
        self.assertEqual(len(res), 0)


if __name__ == "__main__":
    unittest.main()
