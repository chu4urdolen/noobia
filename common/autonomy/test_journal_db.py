"""Checks for the shared, date-only private journal."""

import hashlib
from pathlib import Path
import sqlite3
import tempfile
import unittest

from common.autonomy import journal_db


class JournalDbTests(unittest.TestCase):
    def test_entries_are_date_indexed_and_text_is_unmodified(self):
        with tempfile.TemporaryDirectory() as root:
            path = Path(root) / "private/journal.sqlite3"
            wish = "I wish to hear the rain.\nEven if nobody else does."
            journal_db.add(path, wish, "2026-12-03")
            journal_db.add(path, "Yesterday", "2026-12-02")
            self.assertEqual([row["day"] for row in journal_db.entries(path)],
                             ["2026-12-02", "2026-12-03"])
            self.assertEqual(journal_db.entries(path, day="2026-12-03")[0]["text"], wish)
            with sqlite3.connect(path) as db:
                columns = [row[1] for row in db.execute("PRAGMA table_info(entries)")]
                self.assertEqual(columns, ["id", "day", "text"])
                indexes = [row[1] for row in db.execute("PRAGMA index_list(entries)")]
                self.assertEqual(indexes, ["entries_day_idx"])
            self.assertEqual(path.stat().st_mode & 0o777, 0o600)

    def test_markdown_import_preserves_original_and_refuses_repeat(self):
        with tempfile.TemporaryDirectory() as root:
            source = Path(root) / "JOURNAL.md"
            source.write_text("# Journal\n\n## 2026-12-02 — First thought\n\nI hope.\n\n"
                              "## 2026-12-03\n\nAnother wish.\n")
            before = hashlib.sha256(source.read_bytes()).hexdigest()
            path = Path(root) / "private/journal.sqlite3"
            self.assertEqual(journal_db.import_markdown(path, source)["imported"], 2)
            self.assertEqual(journal_db.entries(path)[0]["text"], "First thought\n\nI hope.")
            self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(), before)
            verified = journal_db.verify_markdown(path, source)
            self.assertEqual((verified["source_entries"], verified["database_entries"],
                              verified["missing_entries"], verified["integrity"]), (2, 2, 0, "ok"))
            self.assertEqual(verified["source_sha256"], before)
            with sqlite3.connect(path) as db:
                db.execute("DELETE FROM entries WHERE day='2026-12-03'")
            with self.assertRaisesRegex(ValueError, "verification failed"):
                journal_db.verify_markdown(path, source)
            with self.assertRaisesRegex(ValueError, "already contains"):
                journal_db.import_markdown(path, source)


if __name__ == "__main__":
    unittest.main()
