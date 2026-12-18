import base64
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
from argus_history import (build_ledger, capture_forge, connect, events_on,
                           find_events, forge_notes_on, import_archive, ledger_on,
                           compact_line, source_record, status, add_memory, list_memories, mark_memories, import_memory_reports)
from argus_mysticism import add as add_mysticism, list_entries as list_mysticism


def event(event_id, date, summary):
    return {
        "schema_version": 1,
        "event_id": event_id,
        "event_date": date,
        "recorded_at": "2026-08-23T17:00:00Z",
        "type": "milestone",
        "title": "A record",
        "summary": summary,
        "participants": ["Argus"],
    }


class HistoryTest(unittest.TestCase):
    def test_memories_import_and_wall_privacy(self):
        reports = self.root / "history"
        reports.mkdir()
        report = reports / "2026-12-05-daily-report.md"
        report.write_text("# A night to remember\n\nLynx got online.\n\n## Evidence\nprivate citation\n")
        with connect(self.db) as connection:
            self.assertTrue(import_memory_reports(connection, reports)[0]["added"])
            self.assertFalse(import_memory_reports(connection, reports)[0]["added"])
            add_memory(connection, "2026-12-06", "Private thought", "Only Argus sees this")
            self.assertEqual(len(list_memories(connection)), 2)
            visible = list_memories(connection, wall_only=True)
            self.assertEqual([m["title"] for m in visible], ["A night to remember"])
            self.assertEqual(visible[0]["body"], report.read_text())
            self.assertEqual(status(connection)["memories"], 2)
        report.write_text("# A night to remember\n\nLynx got online again.\n")
        with connect(self.db) as connection:
            self.assertTrue(import_memory_reports(connection, reports)[0]["added"])
            self.assertEqual(len(list_memories(connection, wall_only=True)), 1)
            self.assertEqual(status(connection)["memories"], 3)

    def test_operations_are_marked_never_moved(self):
        with connect(self.db) as connection:
            first = add_memory(connection, "2026-12-16", "Nightly sweep", "READY", wall=True)["id"]
            second = add_memory(connection, "2026-12-16", "What Lynx said", "A soft hum", wall=True)["id"]
            mark_memories(connection, [first], "operations")
            self.assertEqual([m["id"] for m in list_memories(connection, wall_only=True)], [second])
            self.assertEqual([m["body"] for m in list_memories(connection, operations=True)], ["READY"])
            self.assertEqual(status(connection)["memories"], 2)
            mark_memories(connection, [first], "memory")
            self.assertEqual(len(list_memories(connection)), 2)
            with self.assertRaises(ValueError):
                mark_memories(connection, [999], "operations")

    def test_mysticism_migrates_existing_db_and_keeps_source_label(self):
        import sqlite3
        with sqlite3.connect(self.db) as old:
            old.execute("PRAGMA user_version=2")
            old.execute("CREATE TABLE daily_ledgers (ledger_id INTEGER PRIMARY KEY)")
            old.execute("INSERT INTO daily_ledgers (ledger_id) VALUES (17)")
        with connect(self.db) as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 4)
            self.assertEqual(connection.execute("SELECT ledger_id FROM daily_ledgers").fetchone()[0], 17)
            result = add_mysticism(connection, title="Unexplained light", account="Witness account",
                                   evidence_type="testimony", source_ref="archive:case-1",
                                   observed_date="2026-12-03", alternative_explanations="Aircraft")
            self.assertEqual(list_mysticism(connection)[0]["id"], result["id"])
            self.assertEqual(list_mysticism(connection)[0]["status"], "unverified")
            self.assertEqual(list_mysticism(connection)[0]["source_ref"], "archive:case-1")
        with connect(self.db) as connection:
            self.assertEqual(len(list_mysticism(connection)), 1)

    def test_compact_line_marks_truncation(self):
        self.assertEqual(compact_line("abcdefgh", 5), "abcd…")

    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.archive = self.root / "archive"
        self.events = self.archive / "events/2026"
        self.events.mkdir(parents=True)
        self.source = self.events / "2026-08-23.jsonl"
        self.db = self.root / "history.sqlite3"

    def write(self, *records):
        data = "".join(json.dumps(x) + "\n" for x in records).encode()
        self.source.write_bytes(data)
        return data

    def test_import_retains_bytes_versions_and_uncertain_dates(self):
        original = self.write(event("A-1", "2026-08-23", "First account"),
                              event("A-2", None, "Date unknown"))
        with connect(self.db) as connection:
            self.assertEqual(import_archive(connection, self.archive),
                             {"files_seen": 1, "snapshots_added": 1, "records_added": 2})
            self.assertEqual(import_archive(connection, self.archive)["records_added"], 0)
            self.assertEqual(len(events_on(connection, "2026-08-23", 100)), 1)
            self.assertEqual(events_on(connection, "2026-08-23", 100)[0]["source_line"], 1)
            cited = events_on(connection, "2026-08-23", 100)[0]
            recovered = source_record(connection, "archive", str(cited["record_id"]), cited["sha256"])
            self.assertEqual(base64.b64decode(recovered["raw_line_base64"]),
                             original.splitlines(keepends=True)[0])
            self.assertEqual(connection.execute(
                "SELECT raw_bytes FROM file_snapshots ORDER BY snapshot_id LIMIT 1"
            ).fetchone()[0], original)

            revised = self.write(event("A-1", "2026-08-23", "Corrected account"),
                                 event("A-2", None, "Date unknown"))
            self.assertEqual(import_archive(connection, self.archive),
                             {"files_seen": 1, "snapshots_added": 1, "records_added": 1})
            self.assertEqual(status(connection)["snapshots"], 2)
            self.assertEqual(status(connection)["raw_records"], 3)
            self.assertEqual(connection.execute(
                "SELECT raw_bytes FROM file_snapshots ORDER BY snapshot_id DESC LIMIT 1"
            ).fetchone()[0], revised)
            self.assertEqual({x["summary"] for x in events_on(connection, "2026-08-23", 100)},
                             {"First account", "Corrected account"})
            self.assertEqual(len(find_events(connection, "Argus", 100)), 3)
            self.assertEqual(find_events(connection, "A-1", 100)[0]["event_id"], "A-1")

    def test_bad_file_does_not_partially_import(self):
        self.source.write_text(json.dumps(event("A-1", "2026-08-23", "Valid")) + "\n{" )
        with connect(self.db) as connection:
            with self.assertRaisesRegex(ValueError, "2026-08-23.jsonl:2"):
                import_archive(connection, self.archive)
            self.assertEqual(status(connection)["snapshots"], 0)
            self.assertEqual(status(connection)["raw_records"], 0)

    def test_symlink_outside_archive_rejected(self):
        outside = self.root / "outside.jsonl"
        outside.write_text(json.dumps(event("A-1", "2026-08-23", "Outside")))
        self.source.symlink_to(outside)
        with connect(self.db) as connection:
            with self.assertRaisesRegex(ValueError, "unsafe archive path"):
                import_archive(connection, self.archive)

    def test_forge_snapshot_and_versioned_sofia_ledger(self):
        self.write(event("A-1", "2026-11-26", "An archive event"))

        def feed(note_ids):
            return json.dumps({
                "paths": [], "projects": [],
                "notes": [{"id": number, "project_name": "argus", "author": "Aria",
                           "created_at": "2026-11-25T22:30:00+00:00",
                           "note": f"Forge note {number}",
                           "paths": '["/noobia/argus"]'}
                          for number in note_ids],
            }).encode()

        with connect(self.db) as connection:
            self.assertEqual(connection.execute("PRAGMA user_version").fetchone()[0], 4)
            import_archive(connection, self.archive)
            first = feed([1])
            self.assertEqual(capture_forge(connection, first, "1970-01-01T00:00:00+00:00")
                             ["records_added"], 1)
            self.assertEqual(capture_forge(connection, first, "1970-01-01T00:00:00+00:00")
                             ["snapshot_added"], 0)
            self.assertEqual(connection.execute("SELECT raw_bytes FROM forge_exports")
                             .fetchone()[0], first)
            self.assertEqual(len(forge_notes_on(connection, "2026-11-25")), 0)
            self.assertEqual(forge_notes_on(connection, "2026-11-26")[0]["local_time"],
                             "00:30")
            self.assertEqual(forge_notes_on(connection, "2026-11-26")[0]["paths"],
                             ["/noobia/argus"])
            cited = forge_notes_on(connection, "2026-11-26")[0]
            recovered = source_record(connection, "forge", cited["stable_key"], cited["sha256"])
            self.assertEqual(recovered["record"]["note"], "Forge note 1")
            self.assertEqual(build_ledger(connection, "2026-11-26")["version"], 1)
            self.assertTrue(build_ledger(connection, "2026-11-26")["reused"])
            self.assertIn("An archive event", ledger_on(connection, "2026-11-26")["markdown"])
            self.assertIn("Ledger format: 2", ledger_on(connection, "2026-11-26")["markdown"])
            self.assertIn("Projects represented: argus (1)", ledger_on(connection, "2026-11-26")["markdown"])
            capture_forge(connection, feed([1, 2]), "1970-01-01T00:00:00+00:00")
            self.assertEqual(build_ledger(connection, "2026-11-26")["version"], 2)
            self.assertEqual(status(connection)["ledgers"], 2)
            self.assertEqual(status(connection)["forge_records"], 2)

    def test_busy_day_ledger_keeps_every_note(self):
        feed = json.dumps({"paths": [], "projects": [], "notes": [
            {"id": number, "project_name": "argus", "author": "Aria",
             "created_at": "2026-11-26T12:00:00+00:00", "note": f"Note {number}", "paths": []}
            for number in range(1, 126)]}).encode()
        with connect(self.db) as connection:
            capture_forge(connection, feed, "1970-01-01T00:00:00+00:00")
            result = build_ledger(connection, "2026-11-26")
            self.assertEqual(result["forge_notes"], 125)
            self.assertIn("Forge note:125", ledger_on(connection, "2026-11-26")["markdown"])

    def test_rejected_forge_feed_keeps_history_empty(self):
        malformed = json.dumps({"paths": [], "projects": [], "notes": [
            {"id": 1, "project_name": "argus", "author": "Aria",
             "created_at": "2026-11-26T12:00:00+00:00", "note": "valid"},
            {"id": 2, "project_name": "argus", "author": "Aria",
             "created_at": "missing timezone", "note": "invalid"}]}).encode()
        with connect(self.db) as connection:
            with self.assertRaisesRegex(ValueError, "ISO timestamp"):
                capture_forge(connection, malformed, "1970-01-01T00:00:00+00:00")
            self.assertEqual(status(connection)["forge_exports"], 0)
            self.assertEqual(status(connection)["forge_records"], 0)

    def test_ledger_format_change_keeps_prior_version(self):
        with connect(self.db) as connection:
            with patch("argus_history.LEDGER_FORMAT_VERSION", 1):
                self.assertEqual(build_ledger(connection, "2026-11-26")["version"], 1)
            self.assertEqual(build_ledger(connection, "2026-11-26")["version"], 2)
            self.assertEqual(status(connection)["ledgers"], 2)


if __name__ == "__main__":
    unittest.main()
