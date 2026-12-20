"""Iris's terms for Argus collecting her journal (forge #1798): only entries older
than a day, never while a conversation of hers is running, and nothing at all before
her yes switches it on."""
from datetime import datetime, timedelta
import json
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest
from unittest.mock import patch
from zoneinfo import ZoneInfo

NOOBIA = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(NOOBIA / "argus/tools"))
sys.path.insert(0, str(NOOBIA / "common/autonomy"))
import argus_journal_sync  # noqa: E402
import journal_db  # noqa: E402


def day(back):
    return (datetime.now(ZoneInfo("Europe/Sofia")).date() - timedelta(days=back)).isoformat()


class IrisTermsTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.journal = self.root / "memory/journal.sqlite3"
        self.journal.parent.mkdir()
        self.jobs = self.root / "jobs"
        self.jobs.mkdir()
        for back, text in ((0, "today"), (1, "yesterday"), (2, "two days ago"), (9, "last week")):
            journal_db.add(self.journal, text, day(back))
        self.switch = self.root / "iris-journal-collect-on"

    def run_on_her_side(self):
        """Run the exact script that would run on her NanoPi, here, against a scratch journal."""
        argv = [sys.executable, "-c", argus_journal_sync.IRIS_EXPORT,
                str(self.journal), str(NOOBIA / "common/autonomy"), str(self.jobs)]
        return subprocess.run(argv, capture_output=True, timeout=30, check=False)

    def test_only_entries_older_than_a_day_leave_her(self):
        out = self.run_on_her_side()
        self.assertEqual(out.returncode, 0, out.stderr)
        doc = json.loads(out.stdout)
        self.assertEqual([e["text"] for e in doc["entries"]], ["last week", "two days ago"])
        self.assertEqual(doc["filter"]["through_day"], day(2))

    def test_nothing_leaves_her_mid_conversation(self):
        (self.jobs / "abc.running").write_text("{}")
        out = self.run_on_her_side()
        self.assertEqual(out.stdout.strip(), b"BUSY")

    def test_off_until_her_yes(self):
        with patch.object(argus_journal_sync, "IRIS_SWITCH", self.switch):
            def never(*a, **k):
                raise AssertionError("must not contact Iris while switched off")
            self.assertEqual(argus_journal_sync.iris_export(run=never), "off")

    def test_switched_on_reads_her_filtered_copy(self):
        self.switch.write_text("")
        produced = self.run_on_her_side()

        def fake_run(argv, **kwargs):
            self.assertIn("HostKeyAlias=10.42.77.28", argv)
            return produced
        with patch.object(argus_journal_sync, "IRIS_SWITCH", self.switch):
            data, version = argus_journal_sync.iris_export(run=fake_run)
        self.assertNotIn(b"yesterday", data)
        self.assertNotIn(b"today", data)
        # same filtered copy, same version: Argus does not store it twice
        with patch.object(argus_journal_sync, "IRIS_SWITCH", self.switch):
            self.assertEqual(argus_journal_sync.iris_export(run=fake_run)[1], version)

    def test_offline_is_unavailable_not_an_error(self):
        self.switch.write_text("")
        with patch.object(argus_journal_sync, "IRIS_SWITCH", self.switch):
            gone = subprocess.CompletedProcess([], 255, b"", b"refused")
            self.assertEqual(argus_journal_sync.iris_export(run=lambda *a, **k: gone), "unavailable")


if __name__ == "__main__":
    unittest.main()
