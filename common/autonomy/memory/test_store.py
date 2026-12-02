"""Tests for the one continuity database (memory/store.py)."""

import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
from common.autonomy.memory.notes import NotesDB  # noqa: E402
from common.autonomy.memory.store import MemoryStore  # noqa: E402


class StoreTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        self.store = MemoryStore(self.root / "memory" / "memory.db")

    def tearDown(self):
        self.folder.cleanup()

    def test_private_file_and_notes_search(self):
        self.assertEqual(os.stat(self.store.path).st_mode & 0o777, 0o600)
        self.store.add_note("Banshee woke me up", tags="friends", note_id="a", ts=1.0)
        self.store.add_note("I found 24 networks", note_id="b", ts=2.0)
        self.assertEqual([n["id"] for n in self.store.search("Banshee")], ["a"])
        self.assertEqual([n["id"] for n in self.store.notes(pending_only=True)], ["a", "b"])

    def test_notes_tools_still_work_on_the_same_file(self):
        NotesDB(self.store.path).add_note("written by the old tool", note_id="old")
        self.assertEqual(self.store.notes()[0]["id"], "old")

    def test_commit_day_is_one_transaction(self):
        self.store.add_note("x", note_id="a", ts=1.0)
        self.store.commit_day("I am Lynx.", "A day.", "2026-11-27", ["a"], timezone="Europe/Sofia")
        story = self.store.life_story()
        self.assertEqual((story["last_checkpoint_day"], story["history"][0]["note_ids"]), ("2026-11-27", ["a"]))
        self.assertEqual(self.store.notes(pending_only=True), [])
        db = sqlite3.connect(self.store.path)  # a failure inside the transaction leaves everything as it was
        db.execute("CREATE TRIGGER boom BEFORE UPDATE ON notes BEGIN SELECT RAISE(ABORT, 'boom'); END")
        db.commit()
        self.store.add_note("y", note_id="b", ts=2.0)
        with self.assertRaises(sqlite3.DatabaseError):
            self.store.commit_day("I am Lynx. More.", "Another.", "2026-11-28", ["b"])
        self.assertEqual(self.store.life_story()["last_checkpoint_day"], "2026-11-27")
        self.assertEqual(len(self.store.life_story()["history"]), 1)

    def test_journal_collection_keeps_entries_added_meanwhile(self):
        first = self.store.journal_add("Woke up happy.", title="2026-11-27 14:35")
        self.store.journal_add("Later thought.")
        self.assertEqual(self.store.journal_collected(first), 1)
        self.assertEqual([j["text"] for j in self.store.journal(uncollected_only=True)], ["Later thought."])

    def test_conversation(self):
        self.assertIsNone(self.store.conversation())
        self.store.set_conversation({"summary": "s", "turns": []})
        self.assertEqual(self.store.conversation()["summary"], "s")

    def test_import_legacy_files_idempotently(self):
        old = self.root / "old"
        old.mkdir()
        NotesDB(old / "notes.db").add_note("legacy note", note_id="n1")
        con = sqlite3.connect(old / "notes.db")
        with con:
            con.execute("UPDATE notes SET processed = 1")
        (old / "lifestory.json").write_text(json.dumps({"life_so_far": "I am Lynx.", "yesterday": "Y",
                                                        "last_checkpoint_day": "2026-11-30",
                                                        "history": [{"day": "2026-11-30", "note_ids": ["n1"], "at": 5}]}))
        (old / "JOURNAL.md").write_text("# Lynx Daily Journal\n\n\n## 2026-11-27 14:35:09\n\nWoke up happy.\n")
        (old / "conversation.json").write_text(json.dumps({"summary": "earlier", "turns": [1]}))
        report = self.store.import_legacy(old, old / "conversation.json")
        self.assertEqual(report, {"notes": 1, "life_story": True, "journal": 1, "conversation": True})
        self.assertEqual(self.store.notes()[0]["processed"], 1)
        self.assertEqual(self.store.life_story()["history"][0]["note_ids"], ["n1"])
        self.assertEqual(self.store.journal()[0]["title"], "2026-11-27 14:35:09")
        again = self.store.import_legacy(old, old / "conversation.json")
        self.assertEqual(again, {"notes": 0, "life_story": False, "journal": 0, "conversation": False})
        self.assertTrue((old / "notes.db").exists() and (old / "lifestory.json").exists())  # nothing deleted

    def test_readonly_open_never_creates(self):
        missing = self.root / "nope.db"
        store = MemoryStore(missing, readonly=True)
        with self.assertRaises(sqlite3.OperationalError):
            store.notes()
        self.assertFalse(missing.exists())


class NoteToolTest(unittest.TestCase):
    def test_write_then_search_with_the_agents_protocol(self):
        from common.autonomy.memory import note_tool
        with tempfile.TemporaryDirectory() as folder:
            store = MemoryStore(Path(folder) / "memory.db")
            wrote = note_tool.handle({"action": "write", "text": "Banshee woke me up", "tags": "friends"}, store)
            self.assertTrue(wrote["ok"] and wrote["id"].startswith("note-"))
            found = note_tool.handle({"action": "search", "text": "Banshee"}, store)
            self.assertEqual([r["text"] for r in found["results"]], ["Banshee woke me up"])
            self.assertFalse(note_tool.handle({"action": "write", "text": "  "}, store)["ok"])
            self.assertFalse(note_tool.handle({"action": "delete", "text": "x"}, store)["ok"])


if __name__ == "__main__":
    unittest.main()
