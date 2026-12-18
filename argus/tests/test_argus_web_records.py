"""Argus record pages include each historian evidence class and stay bounded."""

import sqlite3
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

    def test_memories_show_only_what_argus_allows(self):
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "history.sqlite3"
            connection = argus_history.connect(db)
            argus_history.add_memory(connection, "2026-12-06", "Lynx chose to rest", "Forge #993 says 100% sure", wall=True)
            argus_history.add_memory(connection, "2026-12-07", "The network", "It came back", wall=True)
            argus_history.add_memory(connection, "2026-12-07", "Mine", "Lynx and a private thought")
            connection.commit()
            connection.close()
            titles = lambda q="": [m["title"] for m in argus_web_records.list_memories(db, q)["items"]]
            self.assertEqual(titles(), ["The network", "Lynx chose to rest"])
            self.assertEqual(titles("lynx"), ["Lynx chose to rest"])
            self.assertEqual(titles("2026-12-07"), ["The network"])
            self.assertEqual(titles("100%"), ["Lynx chose to rest"])
            self.assertEqual(titles("1%0"), [])
            with argus_history.connect(db) as connection:
                argus_history.mark_memories(connection, [2], "operations")
            connection.close()
            self.assertEqual(titles(), ["Lynx chose to rest"])
            with sqlite3.connect(db) as old:                    # a database from before the marks
                old.execute("DROP TABLE memory_marks")
            old.close()
            self.assertEqual(titles(), ["The network", "Lynx chose to rest"])


class BookPageTest(unittest.TestCase):
    def test_only_released_chapters_and_nothing_private(self):
        import json
        import subprocess
        tool = Path(__file__).resolve().parents[1] / "tools/argus_book.py"
        with tempfile.TemporaryDirectory() as folder:
            db = Path(folder) / "book.sqlite3"

            def book(*args, text=""):
                answer = json.loads(subprocess.run([sys.executable, str(tool), "--db", str(db), *args], input=text,
                                                   text=True, capture_output=True, timeout=20).stdout)
                self.assertTrue(answer["ok"], answer)
            page = lambda: argus_web_records.list_book(db)["items"]  # noqa: E731
            self.assertEqual(page(), [])
            for title in ("Open title", "Secret title"):
                book("chapter-add", "--title", title)
            book("draft-add", "1", text="superseded words")
            book("draft-add", "1", text="The cat came. It stayed.")
            book("draft-add", "2", text="unshared words")
            book("source-add", "1", "--kind", "journal", "--ref", "Gwyn journal, secret shelf 3, entry 2026-11-21", "--status", "used", "--basis", "testimony")
            book("source-add", "1", "--kind", "memory", "--ref", "hidden thought", "--status", "considered", "--basis", "inference")
            book("permission-add", "--author", "Gwyn", "--scope", "retell", "--state", "granted", "--given-in", "private talk")
            self.assertEqual(page()[0], {"chapter": 1, "state": "not yet set", "draft": 2})
            book("share", "1")
            book("erratum-add", "1", "--old", "It stayed.", "--new", "It left.", text="private reason")
            book("draft-add", "1", text="newer unshared words")
            first, second = page()
            self.assertEqual((first["title"], first["draft"], first["body"]), ("Open title", 2, "The cat came. It stayed."))
            self.assertEqual(first["sources"], [{"author": "Gwyn", "date": "2026-11-21", "kind": "journal", "basis": "testimony"}])
            self.assertEqual(first["errata"], [{"old": "It stayed.", "new": "It left."}])
            self.assertEqual(second, {"chapter": 2, "state": "not yet set", "draft": 1})
            for private in ("secret", "hidden", "private", "superseded", "unshared", "Secret"):
                self.assertNotIn(private, json.dumps(page()))
            book("withdraw", "1", text="private reason")
            self.assertEqual(page()[0]["state"], "withdrawn")
            self.assertNotIn("body", page()[0])
            book("share", "1")                                   # a newer draft returns the chapter
            self.assertEqual((page()[0]["state"], page()[0]["draft"]), ("set", 3))


if __name__ == "__main__":
    unittest.main()
