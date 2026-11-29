"""Crash-safe relay-to-agent handoff checks."""

import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
from pump import pump  # noqa: E402


class PumpTest(unittest.TestCase):
    def test_short_command_takeover_is_recorded_without_agent_flood(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "senses.sqlite3"
            with sqlite3.connect(db) as conn:
                conn.execute("CREATE TABLE events "
                             "(id TEXT PRIMARY KEY, utc TEXT, source TEXT, kind TEXT, "
                             "raw TEXT, delivered INTEGER DEFAULT 0)")
                conn.executemany("INSERT INTO events VALUES (?,?,?,?,?,0)", [
                    ("iris-" + "1" * 32, "2026-11-29T00:00:00Z", "neo.usb", "LINK_DOWN", "ConnectionError"),
                    ("iris-" + "2" * 32, "2026-11-29T00:00:03Z", "neo.usb", "LINK_UP", "USB"),
                ])
            result = pump(db, root / "state", HERE / "patterns.json")
            self.assertEqual((result["handled"], result["ignored"], result["queued"]), (2, 2, 0))
            self.assertEqual(list((root / "state/jobs").glob("*.pending")), [])

    def test_replay_creates_one_job_per_event(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            db = root / "senses.sqlite3"
            with sqlite3.connect(db) as conn:
                conn.execute("CREATE TABLE events "
                             "(id TEXT PRIMARY KEY, utc TEXT, source TEXT, kind TEXT, "
                             "raw TEXT, delivered INTEGER DEFAULT 0)")
                conn.execute("INSERT INTO events VALUES (?,?,?,?,?,0)",
                             ("iris-" + "a" * 32, "2026-11-29T00:00:00Z",
                              "neo.usb", "LINK_DOWN", "USB lost"))
            state = root / "state"
            patterns = HERE / "patterns.json"
            self.assertEqual(pump(db, state, patterns)["queued"], 1)
            self.assertEqual(pump(db, state, patterns)["queued"], 0)
            self.assertEqual(len(list((state / "jobs").glob("*.pending"))), 1)
            with sqlite3.connect(db) as conn:
                conn.execute("UPDATE events SET delivered=0")  # crash before marker
            self.assertEqual(pump(db, state, patterns)["queued"], 1)
            self.assertEqual(len(list((state / "jobs").glob("*.pending"))), 1)


if __name__ == "__main__":
    unittest.main()
