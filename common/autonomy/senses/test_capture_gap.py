"""Capture-gap sense: stale feeds, notes behind, jobs, clock, boot, the 'noticed nothing' log."""
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
os.environ.setdefault("NOOBIA", str(ROOT))
from common.autonomy.senses import capture_gap as cg  # noqa: E402

NOW = 1797030000.0          # 2026-12-11T22:20:00Z
HOUR = 3600


def iso(t):
    from datetime import datetime, timezone
    return datetime.fromtimestamp(t, timezone.utc).isoformat(timespec="seconds")


class Fixture(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        self.dir = Path(d.name)
        self.history = self.dir / "history.sqlite3"
        self.jobs = self.dir / "jobs.sqlite3"
        con = sqlite3.connect(self.history)
        con.executescript("CREATE TABLE forge_exports(captured_at TEXT);"
                          "CREATE TABLE forge_records(kind TEXT, source_id TEXT);")
        con.execute("INSERT INTO forge_exports VALUES (?)", (iso(NOW - 2 * HOUR),))
        con.execute("INSERT INTO forge_records VALUES ('note', '1268'), ('path', '0')")
        con.commit(); con.close()
        con = sqlite3.connect(self.jobs)
        con.execute("CREATE TABLE jobs(state TEXT, started_at TEXT)")
        con.commit(); con.close()
        self.boot = self.dir / "boot_id"
        self.boot.write_text("fa6b0391-5326-46eb-96b2-72544e95c4cf\n")
        self.pushed = self.dir / "presence.json"
        self.push(1268)
        self.config = {
            "boot_id_file": str(self.boot), "log": str(self.dir / "log.jsonl"),
            "state": str(self.dir / "state.json"), "pause_temp_c": 80,
            "feeds": [{"name": "forge_export", "db": str(self.history),
                       "sql": "SELECT max(captured_at) FROM forge_exports", "max_age_h": 30}],
            "notes": {"db": str(self.history),
                      "sql": "SELECT max(CAST(source_id AS INTEGER)) FROM forge_records WHERE kind='note'",
                      "pushed": str(self.pushed), "pushed_key": "forge.max_archived_note_id", "grace_h": 2},
            "jobs": {"db": str(self.jobs), "stuck_min": 30},
        }
        self.now, self.synced, self.temp = NOW, True, 45.0

    def push(self, n):
        self.pushed.write_text(json.dumps({"heartbeat": NOW, "forge": {"max_archived_note_id": n}}))

    def look(self, dry_run=False):
        result, code = cg.run(self.config, dry_run=dry_run, now_fn=lambda: self.now,
                              synced_fn=lambda: self.synced, temp_fn=lambda: self.temp)
        self.assertEqual(code, 0, result)
        return result["emitted"]

    def log(self):
        return [json.loads(l) for l in Path(self.config["log"]).read_text().splitlines()]


class CaptureGapTest(Fixture):
    def test_quiet_run_logs_noticed_nothing(self):
        self.assertEqual(self.look(), [])
        row = self.log()[-1]
        self.assertEqual((row["noticed"], row["boot"], row["ok"]), ("nothing", "fa6b0391", True))

    def test_stale_feed_once_then_fresh(self):
        self.now = NOW + 40 * HOUR
        lines = self.look()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("NOOBIA P1 capture gap.stale"), lines)
        self.assertIn("boot=fa6b0391", lines[0])
        self.assertEqual(self.look(), [])                         # no repeat while still stale
        con = sqlite3.connect(self.history)
        con.execute("INSERT INTO forge_exports VALUES (?)", (iso(self.now),)); con.commit(); con.close()
        self.assertTrue(self.look()[0].startswith("NOOBIA P5 capture gap.fresh"))

    def test_unsynced_clock_holds_age_checks(self):
        self.synced, self.now = False, NOW + 40 * HOUR
        lines = self.look()
        self.assertEqual([l.split()[3] for l in lines], ["clock.unsynced"])
        self.synced = True
        self.assertEqual(sorted(l.split()[3] for l in self.look()), ["clock.synced", "gap.stale"])

    def test_notes_behind_after_grace_then_caught_up(self):
        self.push(1296)
        self.assertEqual(self.look(), [])                         # inside the grace period
        self.now = NOW + 3 * HOUR
        lines = self.look()
        self.assertTrue(lines[0].startswith("NOOBIA P1 capture notes.behind"), lines)
        self.assertIn("behind=28", lines[0])
        con = sqlite3.connect(self.history)
        con.execute("INSERT INTO forge_records VALUES ('note', '1296')"); con.commit(); con.close()
        self.assertTrue(self.look()[0].startswith("NOOBIA P5 capture notes.caught_up"))

    def exact(self, ranges, top=1268):
        self.config["notes"].update(ids_sql="SELECT DISTINCT CAST(source_id AS INTEGER) FROM forge_records WHERE kind='note'",
                                    pushed_ids_key="forge.archived_note_ids")
        self.pushed.write_text(json.dumps({"forge": {"max_archived_note_id": top, "archived_note_ids": ranges}}))

    def test_an_old_note_archived_late_is_seen_below_the_newest_one(self):
        self.exact("1000-1001,1268")                              # newest id equal, two old ones missing
        self.assertEqual(self.look(), [])
        self.now = NOW + 3 * HOUR
        lines = self.look()
        self.assertEqual(len(lines), 1)
        self.assertTrue(lines[0].startswith("NOOBIA P1 capture notes.behind"), lines)
        self.assertIn("behind=2", lines[0])
        self.assertIn("1000,1001", lines[0])

    def test_one_ahead_and_one_behind_do_not_cancel_out(self):
        self.exact("1000", top=1000)                              # he holds 1268 (opened again), lacks 1000: counts equal
        self.look()
        self.now = NOW + 3 * HOUR
        self.assertEqual([l.split()[1] + l.split()[3] for l in self.look()], ["P1notes.behind", "P5notes.ahead"])
        self.now += HOUR
        self.assertEqual(self.look(), [])                         # each said once

    def test_before_nexus_pushes_ids_the_newest_number_still_counts(self):
        self.exact("", top=1296)
        self.pushed.write_text(json.dumps({"forge": {"max_archived_note_id": 1296}}))
        self.look()
        self.now = NOW + 3 * HOUR
        self.assertIn("behind=28", self.look()[0])

    def test_damaged_ranges_fall_back_and_never_raise(self):
        self.exact("1-x,,9")
        self.assertEqual(self.look(), [])
        self.assertNotIn("missing", self.log()[-1]["observed"]["notes"])

    def test_no_pushed_number_means_no_judgement(self):
        self.pushed.unlink()
        self.now = NOW + 5 * HOUR
        self.assertEqual(self.look(), [])
        self.assertIsNone(self.log()[-1]["observed"]["notes"]["forge"])

    def test_failed_and_stuck_jobs(self):
        con = sqlite3.connect(self.jobs)
        con.execute("INSERT INTO jobs VALUES ('failed', NULL)")
        con.execute("INSERT INTO jobs VALUES ('running', datetime('now', '-2 hours'))")
        con.commit(); con.close()
        events = sorted(l.split()[3] for l in self.look())
        self.assertEqual(events, ["jobs.failed", "jobs.stuck"])
        self.assertEqual(self.look(), [])

    def test_new_boot_is_noticed(self):
        self.look()
        self.boot.write_text("0badc0de-0000-0000-0000-000000000000\n")
        lines = self.look()
        self.assertTrue(lines[0].startswith("NOOBIA P5 capture boot.new"), lines)
        self.assertIn("prev=fa6b0391", lines[0])

    def test_hot_pi_pauses_and_says_so(self):
        self.temp, self.now = 85.0, NOW + 40 * HOUR
        self.assertEqual(self.look(), [])
        self.assertTrue(self.log()[-1]["paused"])

    def test_dry_run_changes_nothing(self):
        self.now = NOW + 40 * HOUR
        self.assertEqual(len(self.look(dry_run=True)), 1)
        self.assertFalse(Path(self.config["log"]).exists())
        self.assertFalse(Path(self.config["state"]).exists())

    def test_databases_are_opened_read_only(self):
        with self.assertRaises(sqlite3.OperationalError):
            cg.read_one(str(self.history), "INSERT INTO forge_exports VALUES ('x')")

    @unittest.skipIf(os.geteuid() == 0, "root ignores folder permissions")
    def test_wal_database_in_a_read_only_folder(self):
        folder = Path(tempfile.mkdtemp())
        self.addCleanup(lambda: (folder.chmod(0o755), __import__("shutil").rmtree(folder)))
        db = str(folder / "w.db")
        con = sqlite3.connect(db)
        con.execute("PRAGMA journal_mode=wal"); con.execute("CREATE TABLE t(a)")
        con.execute("INSERT INTO t VALUES (7)"); con.commit(); con.close()   # clean close: no -wal/-shm left
        self.assertFalse(Path(db + "-wal").exists())
        folder.chmod(0o555)
        self.assertEqual(cg.read_one(db, "SELECT max(a) FROM t"), 7)

    def test_argus_config_is_valid(self):
        config = json.loads((ROOT / "argus/watcher/capture_gap.json").read_text())
        self.assertTrue({"log", "state", "feeds", "notes", "jobs"} <= config.keys())
        self.assertNotIn("/private/", json.dumps(config))          # his never-touch list


if __name__ == "__main__":
    unittest.main()
