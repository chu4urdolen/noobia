import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import walk_diary as wd  # noqa: E402


class WalkDiaryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        os.environ.update(NOOBIA_WALKS_DIR=str(t / "walks"), LYNX_MOTION_STATE=str(t / "motion.json"),
                          LYNX_GNSS_FIX=str(t / "fix.json"), NOOBIA_WINDOWS_DIR=str(t / "windows"))
        (t / "windows").mkdir()
        self.t, self.spawned = t, []

    def tearDown(self):
        self.tmp.cleanup()

    def motion(self, activity, ts):
        (self.t / "motion.json").write_text(json.dumps({"activity": activity, "last_ts": ts}))

    def test_walk(self):
        t0 = 1_800_000_000.0
        r = wd.act({"action": "start", "name": "park"}, t0, spawn=lambda: self.spawned.append(1))
        self.assertEqual(self.spawned, [1])
        self.assertIn("already", wd.act({"action": "start"}, t0 + 5, spawn=lambda: None)["sentence"])
        # the walker's samples: 4 moving, 2 resting, 1 with a stale motion sense
        walk = json.loads((self.t / "walks/current.json").read_text())
        for i, act in enumerate(["moving"] * 4 + ["resting"] * 2):
            now = t0 + 30 * (i + 1)
            self.motion(act, now - 1)
            (self.t / "fix.json").write_text(json.dumps({"lat": 42.6977, "lon": 23.3219, "time": now}))
            wd.sample(walk, now)
        wd.sample(walk, t0 + 1000)
        (self.t / "walks/current.json").write_text(json.dumps(walk))
        (self.t / "windows/0001.json").write_text(json.dumps({"number": 1, "time": t0 + 100, "name": "a red door"}))
        (self.t / "windows/0002.json").write_text(json.dumps({"number": 2, "time": t0 - 100, "caption": "before"}))
        self.assertIn("moving 2 min", wd.act({"action": "status"}, t0 + 200)["sentence"])
        e = wd.act({"action": "stop", "note": "cold but lovely"}, t0 + 1800)
        self.assertIn("Welcome home! Walk 1 \"park\"", e["sentence"])
        self.assertIn("30 min: moving 2 min, resting 1 min", e["sentence"])
        self.assertIn("1: a red door", e["sentence"])
        self.assertNotIn("before", e["sentence"])
        self.assertIn("GNSS points", e["sentence"])
        self.assertIn("cold but lovely", wd.act({"action": "read", "number": 1})["sentence"])
        self.assertEqual(wd.act({"action": "list"})["count"], 1)
        self.assertFalse(wd.act({"action": "status"})["walking"])

    def test_forgotten_walk_ends_itself(self):
        t0 = 1_800_000_000.0
        wd.act({"action": "start"}, t0, spawn=lambda: None)
        r = wd.act({"action": "status"}, t0 + wd.MAX_WALK_S + 10)
        self.assertFalse(r["walking"])
        e = wd.act({"action": "read", "number": 1})["walk"]
        self.assertEqual(e["ended"], "auto")
        self.assertEqual(e["end"], t0 + wd.MAX_WALK_S)

    def test_walker_process_ends_when_no_walk(self):
        self.assertEqual(wd.walker(sleep=lambda s: None), 0)

    def test_walker_samples_then_stops(self):
        t0 = 1_800_000_000.0
        wd.act({"action": "start"}, t0, spawn=lambda: None)
        clock = iter([t0 + 30, t0 + 60, t0 + wd.MAX_WALK_S + 1])
        self.motion("moving", t0 + 59)
        wd.walker(clock=lambda: next(clock), sleep=lambda s: None)
        e = wd.act({"action": "read", "number": 1})["walk"]
        self.assertEqual(e["moving_min"] + e["unknown_min"], 1)

    def test_full_diary(self):
        (self.t / "walks").mkdir()
        (self.t / "walks/walks.json").write_text(json.dumps([{"number": i} for i in range(1, wd.MAX_WALKS + 1)]))
        with self.assertRaises(ValueError):
            wd.act({"action": "start"}, spawn=lambda: None)


if __name__ == "__main__":
    unittest.main()
