import json
from pathlib import Path
import sqlite3
import tempfile
import unittest

from actions import command_for, execute


class ActionTest(unittest.TestCase):
    def test_bounds_and_durable_feedback(self):
        with self.assertRaises(ValueError):
            command_for("led_rgb", {"red": 255, "green": 0, "blue": 0})
        with self.assertRaises(ValueError):
            command_for("vm_load", {})
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            senses = root / "senses.sqlite3"
            with sqlite3.connect(senses) as db:
                db.execute("CREATE TABLE events (id TEXT PRIMARY KEY,utc TEXT,source TEXT,"
                           "kind TEXT,raw TEXT,delivered INTEGER)")
            calls = []
            def runner(command):
                calls.append(command)
                return "NRP/1 test OK"
            args = {"red": 4, "green": 0, "blue": 0}
            one = execute("a-1", "led_rgb", args, state_path=root / "actions.sqlite3",
                          senses_path=senses, runner=runner)
            two = execute("a-1", "led_rgb", args, state_path=root / "actions.sqlite3",
                          senses_path=senses, runner=runner)
            self.assertEqual(one, two)
            self.assertEqual(calls, [["call", "LED_RGB", "4", "0", "0"]])
            with sqlite3.connect(senses) as db:
                rows = db.execute("SELECT source,kind,raw FROM events").fetchall()
            self.assertEqual(len(rows), 1)
            self.assertEqual(rows[0][:2], ("iris.action", "ACTION_RESULT"))
            self.assertEqual(json.loads(rows[0][2])["action_id"], "a-1")
            cooldown = execute("a-2", "led_rgb", args,
                               state_path=root / "actions.sqlite3", senses_path=senses,
                               runner=runner)
            self.assertEqual(cooldown["state"], "rejected")
            self.assertEqual(len(calls), 1)
            with self.assertRaises(ValueError):
                execute("a-1", "status", {}, state_path=root / "actions.sqlite3",
                        senses_path=senses, runner=runner)
            (root / "disable").touch()
            with self.assertRaises(RuntimeError):
                execute("a-3", "status", {}, state_path=root / "actions.sqlite3",
                        senses_path=senses, runner=runner)


if __name__ == "__main__":
    unittest.main()
