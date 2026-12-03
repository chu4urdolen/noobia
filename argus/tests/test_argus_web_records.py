"""Argus record pages include each historian evidence class and stay bounded."""

import sys
from pathlib import Path
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tools"))
import argus_history
import argus_journals
import argus_archive_summary
import argus_web_records
import argus_mysticism


class RecordPageTest(unittest.TestCase):
    def test_reads_versions_and_preserves_database(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "history.sqlite3"
            connection = argus_history.connect(db)
            argus_mysticism.add(connection, title="A question", account="Witness says so",
                                evidence_type="testimony", source_ref="archive:case-1")
            connection.close()
            connection = argus_journals.connect(db)
            argus_journals.capture(connection, "Aria", b"## Today\nHello\n", 1)
            connection.close()
            connection = argus_archive_summary.connect(db)
            connection.execute("INSERT INTO forge_archive_summaries"
                               "(source_digest,export_sha256,captured_at,note_count,manifest_json,markdown) "
                               "VALUES(?,?,?,?,?,?)", ("a" * 64, "b" * 64, "2026-12-03T00:00:00+00:00", 0, "{}", "Overview"))
            connection.commit()
            connection.close()
            first = argus_web_records.list_records(db, limit=1)
            self.assertEqual(len(first["items"]), 1)
            self.assertEqual(first["next_offset"], 1)
            second = argus_web_records.list_records(db, offset=1)
            categories = {item["category"] for item in argus_web_records.list_records(db)["items"]}
            self.assertEqual(categories, {"Journal snapshot", "Forge archive overview", "Mysticism"})
            self.assertIsNone(second["next_offset"])
            self.assertEqual(len(argus_web_records.list_records(db, query="Aria")["items"]), 1)


if __name__ == "__main__":
    unittest.main()
