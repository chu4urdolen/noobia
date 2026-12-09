import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import time
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import little_bells as lb  # noqa: E402


class LittleBellsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        os.environ["NOOBIA_BELLS_DIR"] = self.tmp.name
        self.spawned = []
        lb.ensure_waiter = lambda: self.spawned.append(1) or "started"
        self.lines = []
        self.emit = lambda p, s, e, f, t: self.lines.append((p, s, e, f, t))

    def tearDown(self):
        self.tmp.cleanup()

    def test_ring_in_minutes_then_rings_once(self):
        now = 1_800_000_000.0
        r = lb.act({"action": "ring", "in_minutes": 5, "text": "finish sketch #5"}, now)
        self.assertTrue(r["ok"])
        self.assertEqual(self.spawned, [1])
        self.assertEqual(lb.ring_due(now + 299, self.emit), now + 300)
        self.assertEqual(self.lines, [])
        self.assertIsNone(lb.ring_due(now + 301, self.emit))
        self.assertEqual(self.lines, [(1, "bells", "bell.rang", {"bell": 1, "late_s": 1},
                                       "Your little bell: finish sketch #5")])
        self.assertEqual(lb.act({"action": "list"}, now)["count"], 0)

    def test_daily_moves_to_tomorrow_and_late_is_told(self):
        now = dt.datetime(2026, 12, 9, 20, 0).timestamp()
        lb.act({"action": "ring", "at": "21:00", "repeat": "daily", "text": "good night"}, now)
        later = dt.datetime(2026, 12, 10, 23, 0).timestamp()   # switched off for a day
        nxt = lb.ring_due(later, self.emit)
        self.assertEqual(dt.datetime.fromtimestamp(nxt), dt.datetime(2026, 12, 11, 21, 0))
        self.assertIn("late by 26 h 0 min", self.lines[0][4])

    def test_at_passed_today_means_tomorrow(self):
        now = dt.datetime(2026, 12, 9, 22, 0).timestamp()
        r = lb.act({"action": "ring", "at": "07:30", "text": "morning"}, now)
        self.assertIn("Thu 10 Dec 07:30", r["sentence"])

    def test_cancel_and_errors(self):
        now = 1_800_000_000.0
        lb.act({"action": "ring", "in_minutes": 1, "text": "a"}, now)
        self.assertIn("Cancelled bell 1", lb.act({"action": "cancel", "number": 1}, now)["sentence"])
        for bad in ({"action": "cancel", "number": 9}, {"action": "ring", "text": "x"},
                    {"action": "ring", "in_minutes": 0, "text": "x"},
                    {"action": "ring", "at": "25:00", "text": "x"},
                    {"action": "ring", "in_minutes": 5, "text": ""},
                    {"action": "ring", "in_minutes": 5, "repeat": "daily", "text": "x"},
                    {"action": "dance"}):
            with self.assertRaises(ValueError):
                lb.act(bad, now)

    def test_at_most_fifty(self):
        now = 1_800_000_000.0
        for i in range(lb.MAX_BELLS):
            lb.act({"action": "ring", "in_minutes": 10, "text": str(i)}, now)
        with self.assertRaises(ValueError):
            lb.act({"action": "ring", "in_minutes": 10, "text": "one too many"}, now)

    def test_cli_and_real_waiter(self):
        """The real tool starts a detached waiter; it rings and ends by itself."""
        emitted = Path(self.tmp.name, "emitted.jsonl")
        env = {**os.environ, "NOOBIA_BELLS_DIR": self.tmp.name, "NOOBIA_BELLS_EMIT_FILE": str(emitted)}
        out = subprocess.run([sys.executable, str(HERE / "little_bells.py")],
                             input=json.dumps({"action": "ring", "in_minutes": 0.5, "text": "hi"}),
                             capture_output=True, text=True, env=env, timeout=10)
        doc = json.loads(out.stdout)
        self.assertTrue(doc["ok"], doc)
        self.assertEqual(doc["waiter"], "started")
        # a second call sees the running waiter
        out2 = subprocess.run([sys.executable, str(HERE / "little_bells.py")],
                              input=json.dumps({"action": "ring", "in_minutes": 60, "text": "later"}),
                              capture_output=True, text=True, env=env, timeout=10)
        self.assertEqual(json.loads(out2.stdout)["waiter"], "running")
        subprocess.run([sys.executable, str(HERE / "little_bells.py")],
                       input=json.dumps({"action": "cancel", "number": 2}), capture_output=True, text=True,
                       env=env, timeout=10)
        deadline = time.time() + 70
        while time.time() < deadline and json.loads(Path(self.tmp.name, "bells.json").read_text())["bells"]:
            time.sleep(1)
        self.assertEqual(json.loads(Path(self.tmp.name, "bells.json").read_text())["bells"], [])
        self.assertEqual(json.loads(emitted.read_text())[4], "Your little bell: hi")


if __name__ == "__main__":
    unittest.main()
