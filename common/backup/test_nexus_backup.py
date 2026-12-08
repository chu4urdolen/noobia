"""Tests for nexus-backup with a small stand-in Noobia and a real restic repository in a temporary folder."""

import json
import os
from pathlib import Path
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parent / "nexus_backup.py"


@unittest.skipUnless(shutil.which("restic"), "restic is not installed")
class NexusBackupTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.root = Path(self.tmp.name) / "noobia"
        for folder in ("common/private", "gwyn/private/deep", "dushich/private/tmp", "dushich/workspace", "lynx/backups"):
            (self.root / folder).mkdir(parents=True)
        (self.root / "gwyn/private/deep/note.txt").write_text("hello")
        (self.root / "dushich/private/tmp/scratch.txt").write_text("scratch")
        (self.root / "lynx/backups/b.tar").write_text("backup")
        self.forge = sqlite3.connect(self.root / "dushich/workspace/forge.db")
        self.addCleanup(self.forge.close)
        self.forge.execute("CREATE TABLE project_notes (id INTEGER)")
        self.forge.execute("INSERT INTO project_notes VALUES (1)")
        self.forge.commit()
        self.journal = sqlite3.connect(self.root / "gwyn/private/journal.sqlite3")
        self.addCleanup(self.journal.close)
        self.journal.execute("PRAGMA journal_mode=WAL")
        self.journal.execute("CREATE TABLE j (t)")
        self.journal.execute("INSERT INTO j VALUES ('only in the WAL')")
        self.journal.commit()  # stays open: the row is in the -wal file
        self.env = dict(os.environ, NOOBIA=str(self.root), NEXUS_BACKUP_REPO=str(Path(self.tmp.name) / "repo"),
                        NEXUS_BACKUP_PRIVATE=str(self.root / "common/private"),
                        NEXUS_BACKUP_TALK_DB=str(Path(self.tmp.name) / "none.db"),
                        RESTIC_CACHE_DIR=str(Path(self.tmp.name) / "cache"))

    def call(self, command, **env):
        done = subprocess.run([sys.executable, str(SCRIPT), command], env={**self.env, **env}, capture_output=True, text=True)
        return done.returncode, json.loads(done.stdout)

    def test_backup_restores_with_live_databases(self):
        self.assertEqual(self.call("run")[0], 1)  # no key yet
        self.assertEqual(self.call("init")[0], 0)
        self.assertEqual((self.root / "common/private/nexus-backup.key").stat().st_mode & 0o777, 0o600)
        self.assertNotEqual(self.call("status")[0], 0)
        for _ in range(2):
            code, result = self.call("run")
            self.assertEqual(code, 0, result)
        self.assertEqual((result["databases"], result["problems"]), (2, []))
        self.assertIn("1 notes", result["proof"])
        self.assertEqual(self.call("status")[0], 0)
        self.assertFalse((self.root / "common/private/staging").exists())
        back = Path(self.tmp.name) / "back"
        subprocess.run(["restic", "restore", "latest", "--target", str(back)], check=True, capture_output=True,
                       env=dict(self.env, RESTIC_REPOSITORY=self.env["NEXUS_BACKUP_REPO"],
                                RESTIC_PASSWORD_FILE=str(self.root / "common/private/nexus-backup.key")))
        names = {p.name for p in back.rglob("*") if p.is_file()}
        self.assertLessEqual({"note.txt", "forge.db", "journal.sqlite3"}, names)
        self.assertFalse({"scratch.txt", "journal.sqlite3-wal", "b.tar"} & names)
        copy = sqlite3.connect(next(back.rglob("journal.sqlite3")))
        self.addCleanup(copy.close)
        self.assertEqual(copy.execute("SELECT t FROM j").fetchone()[0], "only in the WAL")

    def test_lynx_backups_are_their_own_job(self):
        self.call("init")
        code, result = self.call("run-lynx")
        self.assertEqual((code, result["files"]), (0, 1), result)
        self.assertNotEqual(self.call("status")[0], 0)  # only the nightly job counts for status
        self.assertEqual(self.call("run")[0], 0)
        self.assertEqual(self.call("run-lynx")[0], 0)
        self.assertEqual(self.call("run")[0], 0)  # still finds its own newest snapshot

    def test_run_if_due(self):
        self.call("init")
        code, first = self.call("run-if-due")
        self.assertEqual((code, "snapshot" in first), (0, True), first)
        self.assertEqual(self.call("run-if-due")[1]["skipped"], "not due yet")
        state = self.root / "common/private/nexus-backup-state.json"
        old = json.loads(state.read_text())
        state.write_text(json.dumps({**old, "time": old["time"] - 21 * 3600}))
        self.assertIn("snapshot", self.call("run-if-due")[1])

    def test_failures_are_reported(self):
        self.call("init")
        code, result = self.call("run", NEXUS_BACKUP_REPO=str(Path(self.tmp.name) / "missing"))
        self.assertEqual((code, result["ok"]), (1, False))
        self.assertFalse((self.root / "common/private/staging").exists())


if __name__ == "__main__":
    unittest.main()
