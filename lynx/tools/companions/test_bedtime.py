import json
import os
from pathlib import Path
import stat
import sys
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(Path(os.environ.get("NOOBIA", "/noobia")) / "common" / "autonomy" / "tools"))
import bedtime  # noqa: E402
import little_bells  # noqa: E402


class BedtimeTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        t = Path(self.tmp.name)
        self.calls = t / "calls"
        for name, body in (("displayctl", 'echo "$@" >> CALLS\n[ "$1" = status ] && echo \'{"selection": "animate dance"}\'\nexit 0'),
                           ("media", 'cat > /dev/null; echo "media $@" >> CALLS\nexit 0')):
            p = t / name
            p.write_text("#!/bin/sh\n" + body.replace("CALLS", str(self.calls)) + "\n")
            p.chmod(p.stat().st_mode | stat.S_IEXEC)
        bedtime.DISPLAYCTL, bedtime.MEDIA = str(t / "displayctl"), str(t / "media")
        os.environ["NOOBIA_BEDTIME_FILE"] = str(t / "bedtime.json")
        os.environ["NOOBIA_BELLS_DIR"] = str(t / "bells")
        little_bells.ensure_waiter = lambda: "started"
        bedtime.bells = lambda: little_bells

    def tearDown(self):
        self.tmp.cleanup()

    def test_sleep_and_wake(self):
        now = 1_800_000_000.0
        r = bedtime.act({"action": "sleep", "wake_in_minutes": 60, "note": "new song"}, now)
        self.assertTrue(r["ok"], r)
        self.assertEqual(r["problems"], [])
        self.assertIn("little bell 1", r["sentence"])
        self.assertEqual(self.calls.read_text().split("\n")[:3], ["status", "media stop", "pose 01_standing_smile"])
        self.assertTrue(bedtime.act({"action": "status"}, now)["asleep"])
        self.assertIn("already", bedtime.act({"action": "sleep"}, now)["sentence"])
        w = bedtime.act({"action": "wake"}, now + 3900)
        self.assertIn("1 h 5 min", w["sentence"])
        self.assertIn("back to dance", w["sentence"])
        self.assertIn("animate dance", self.calls.read_text())
        self.assertEqual(little_bells.act({"action": "list"}, now)["count"], 0)   # the bell was cancelled
        self.assertFalse(bedtime.act({"action": "status"}, now)["asleep"])

    def test_problems_are_told(self):
        bedtime.MEDIA = "/nonexistent/media"
        r = bedtime.act({"action": "sleep"})
        self.assertTrue(r["ok"])
        self.assertTrue(r["problems"][0].startswith("media:"))
        self.assertIn("Not done", r["sentence"])

    def test_bad_wake(self):
        with self.assertRaises(ValueError):
            bedtime.act({"action": "sleep", "wake_in_minutes": 0})
        with self.assertRaises(ValueError):
            bedtime.act({"action": "sleep", "wake_at": "26:00"})
        self.assertFalse(self.calls.exists())          # nothing was touched


if __name__ == "__main__":
    unittest.main()
