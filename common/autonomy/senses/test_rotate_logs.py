from datetime import datetime, timezone
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rotate_logs  # noqa: E402

NOW = datetime(2026, 12, 21, 3, 0, tzinfo=timezone.utc)


class RotateTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.dir = Path(tmp.name)
        self.log = self.dir / "wire.jsonl"
        self.state = self.dir / "report.json"

    def write(self, *days):
        with self.log.open("a") as fh:
            for d in days:
                fh.write(json.dumps({"t": f"{d}T10:00:00+00:00", "ok": True}) + "\n")

    def reporter_read_all(self):
        st = self.log.stat()
        self.state.write_text(json.dumps({"cursors": {str(self.log): {"inode": st.st_ino, "offset": st.st_size}}}))

    def config(self, **extra):
        return {"logs": [str(self.log)], "reporter_state": str(self.state), "keep_days": 14,
                "max_bytes": 1024 * 1024, **extra}

    def test_rotates_a_fully_read_log_from_an_earlier_day(self):
        self.write("2026-12-20", "2026-12-21")
        self.reporter_read_all()
        out = rotate_logs.run(self.config(), now=NOW)
        self.assertEqual(out["logs"][0]["rotated"], "wire-2026-12-21.jsonl")   # named by its newest line
        self.assertFalse(self.log.exists())
        self.assertEqual(len((self.dir / "wire-2026-12-21.jsonl").read_text().splitlines()), 2)

    def test_a_long_first_file_is_kept_by_its_newest_line(self):
        self.write("2026-12-01", "2026-12-20")       # history since the 1st, first rotation
        self.reporter_read_all()
        out = rotate_logs.run(self.config(), now=NOW)
        self.assertEqual(out["logs"][0]["rotated"], "wire-2026-12-20.jsonl")
        self.assertEqual(out["logs"][0]["removed"], [])

    def test_waits_while_the_reporter_has_unread_lines(self):
        self.write("2026-12-20")
        self.reporter_read_all()
        self.write("2026-12-21")                      # one line the reporter has not seen
        out = rotate_logs.run(self.config(), now=NOW)
        self.assertIsNone(out["logs"][0]["rotated"])
        self.assertIn("reporter", out["logs"][0]["waiting"])
        self.assertTrue(self.log.exists())

    def test_todays_log_stays(self):
        self.write("2026-12-21")
        self.reporter_read_all()
        self.assertIsNone(rotate_logs.run(self.config(), now=NOW)["logs"][0]["rotated"])

    def test_keeps_fourteen_days(self):
        for day in ("2026-12-01", "2026-12-06", "2026-12-07", "2026-12-15"):
            (self.dir / f"wire-{day}.jsonl").write_text("{}\n")
        (self.dir / "capture_gap-2026-11-01.jsonl").write_text("{}\n")   # another log's file: not ours
        out = rotate_logs.run(self.config(), now=NOW)
        self.assertEqual(sorted(out["logs"][0]["removed"]), ["wire-2026-12-01.jsonl", "wire-2026-12-06.jsonl"])
        self.assertTrue((self.dir / "wire-2026-12-07.jsonl").exists())
        self.assertTrue((self.dir / "capture_gap-2026-11-01.jsonl").exists())

    def test_size_cap_removes_oldest_rotated_never_the_current(self):
        for day in ("2026-12-18", "2026-12-19", "2026-12-20"):
            (self.dir / f"wire-{day}.jsonl").write_bytes(b"x" * 600_000)
        self.log.write_bytes(b"y" * 600_000)
        out = rotate_logs.run(self.config(max_bytes=2 * 1024 * 1024), now=NOW)
        self.assertEqual(out["logs"][0]["removed"], ["wire-2026-12-18.jsonl"])
        self.assertTrue(self.log.exists())

    def test_dry_run_changes_nothing(self):
        self.write("2026-12-20")
        self.reporter_read_all()
        (self.dir / "wire-2026-11-01.jsonl").write_text("{}\n")
        before = sorted(os.listdir(self.dir))
        out = rotate_logs.run(self.config(), now=NOW, dry_run=True)
        self.assertEqual(out["logs"][0]["rotated"], "wire-2026-12-20.jsonl")
        self.assertEqual(sorted(os.listdir(self.dir)), before)

    def test_unsafe_settings_are_refused(self):
        with self.assertRaises(ValueError):
            rotate_logs.run(self.config(max_bytes=10), now=NOW)


if __name__ == "__main__":
    unittest.main()
