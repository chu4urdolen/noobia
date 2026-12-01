import hashlib
import json
from pathlib import Path
import sys
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import argus_archive_summary
import argus_forge_sync
import argus_journal_sync
import argus_journals
from argus_forge_feed import parse_feed
from argus_history import capture_forge


class CollectionTest(unittest.TestCase):
    def setUp(self):
        self.temporary = tempfile.TemporaryDirectory()
        self.addCleanup(self.temporary.cleanup)
        self.root = Path(self.temporary.name)
        self.db_path = self.root / "history.sqlite3"

    def test_journal_versions_keep_exact_bytes_and_source(self):
        source = self.root / "JOURNAL.md"
        original = b"# Aria's journal\n\nA thought.\n"
        source.write_bytes(original)
        data, mtime = argus_journal_sync.read_source(source)
        self.assertEqual(data, original)
        with argus_journals.connect(self.db_path) as connection:
            first = argus_journals.capture(connection, "Aria", data, mtime)
            self.assertEqual(first["snapshot_added"], 1)
            self.assertEqual(argus_journals.capture(connection, "Aria", data, mtime)
                             ["snapshot_added"], 0)
            self.assertEqual(connection.execute(
                "SELECT raw_bytes FROM journal_snapshots"
            ).fetchone()[0], original)
            with self.assertRaisesRegex(ValueError, "unregistered"):
                argus_journals.capture(connection, "Unknown", data, mtime)
            source.write_bytes(original + b"Another thought.\n")
            changed, changed_mtime = argus_journal_sync.read_source(source)
            self.assertEqual(argus_journals.capture(connection, "Aria", changed,
                                                    changed_mtime)["snapshot_added"], 1)
            self.assertEqual(argus_journals.status(connection)["Aria"]["versions"], 2)
        self.assertEqual(source.read_bytes(), original + b"Another thought.\n")

    def test_journal_source_symlink_rejected(self):
        real = self.root / "real.md"
        real.write_text("# Journal\n")
        link = self.root / "link.md"
        link.symlink_to(real)
        with self.assertRaises(OSError):
            argus_journal_sync.read_source(link)

    def test_archive_summary_covers_exact_verified_archived_notes(self):
        notes = [
            {"id": 1, "project_name": "lynx", "author": "Aria",
             "created_at": "2026-11-20T12:00:00+00:00",
             "note": "Camera capture reached the archive", "paths": "[]"},
            {"id": 2, "project_name": "nexus_forge", "author": "Gwyn",
             "created_at": "2026-11-21T12:00:00+00:00",
             "note": "The terminal window opened", "paths": "[]"},
        ]
        feed = json.dumps({"paths": [], "projects": [], "notes": notes}).encode()
        export_sha, records = parse_feed(feed)
        archived = [{"id": int(row["source_id"]), "sha256": row["content_sha256"]}
                    for row in records if row["kind"] == "note"]
        manifest = json.dumps({"export_sha256": export_sha,
                               "archived": archived}).encode()
        with argus_archive_summary.connect(self.db_path) as connection:
            with self.assertRaisesRegex(ValueError, "has not reached"):
                argus_archive_summary.capture(connection, manifest)
            capture_forge(connection, feed, "1970-01-01T00:00:00+00:00")
            first = argus_archive_summary.capture(connection, manifest)
            self.assertEqual((first["note_count"], first["summary_added"]), (2, 1))
            self.assertEqual(argus_archive_summary.capture(connection, manifest)
                             ["summary_added"], 0)
            summary = argus_archive_summary.latest(connection)
            self.assertIn("all 2 archived notes across 2 projects", summary["markdown"])
            self.assertIn("**lynx**: 1 notes", summary["markdown"])
            self.assertIn("**nexus_forge**: 1 notes", summary["markdown"])
            self.assertEqual(connection.execute(
                "SELECT COUNT(*) FROM forge_records"
            ).fetchone()[0], 2)
            altered = json.dumps({"export_sha256": export_sha,
                                  "archived": [{"id": 1, "sha256": "0" * 64}]}).encode()
            with self.assertRaisesRegex(ValueError, "missing or changed"):
                argus_archive_summary.capture(connection, altered)

    def test_forge_sync_identifies_archived_notes_without_removing_sources(self):
        first = {"id": 1, "project_name": "lynx", "author": "Aria",
                 "created_at": "2026-11-20T12:00:00+00:00",
                 "note": "An active note", "paths": "[]"}
        second = dict(first, id=2, note="An archived note")
        inclusive = json.dumps({"paths": [], "projects": [],
                                "notes": [first, second]}).encode()
        active = json.dumps({"paths": [], "projects": [], "notes": [first]}).encode()
        inclusive_sha, records = parse_feed(inclusive)
        archived_sha = next(row["content_sha256"] for row in records
                            if row["stable_key"] == "note:2")
        seen_manifest = []

        def fake_run(command, **kwargs):
            if command[0] == str(argus_forge_sync.FORGE_DB):
                return SimpleNamespace(returncode=0, stdout=inclusive if
                                       "--include-archived" in command else active,
                                       stderr=b"")
            if command[-1] == "capture":
                manifest = json.loads(kwargs["input"])
                seen_manifest.append(manifest)
                archived = manifest["archived"]
                digest = hashlib.sha256(json.dumps(archived, sort_keys=True,
                                  separators=(",", ":")).encode()).hexdigest()
                result = {"note_count": len(archived), "source_digest": digest}
            else:
                result = {"sha256": inclusive_sha}
            return SimpleNamespace(returncode=0, stdout=json.dumps(result).encode(),
                                   stderr=b"")

        with patch.object(argus_forge_sync.subprocess, "run", side_effect=fake_run):
            result = argus_forge_sync.sync("1970-01-01T00:00:00+00:00")
        self.assertEqual(seen_manifest[0]["archived"],
                         [{"id": 2, "sha256": archived_sha}])
        self.assertEqual(result["archive_summary"]["note_count"], 1)


if __name__ == "__main__":
    unittest.main()
