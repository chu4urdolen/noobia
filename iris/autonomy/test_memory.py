import json
from contextlib import closing
from pathlib import Path
import sqlite3
import tempfile
import unittest

from memory import connect, import_responses, meaning_search, remember


class MemoryTest(unittest.TestCase):
    def test_reply_replay_and_semantic_recall(self):
        try:
            import numpy  # noqa: F401
            import fastembed  # noqa: F401
        except ImportError:
            self.skipTest("semantic search uses the forge virtual environment")
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            with closing(sqlite3.connect(root / "responses.sqlite3")) as source:
                source.execute("CREATE TABLE responses (job_id TEXT, event_ids TEXT, "
                               "response TEXT, created_utc TEXT)")
                source.executemany("INSERT INTO responses VALUES(?,?,?,?)", [
                    ("sound", json.dumps(["iris-a"]), "Iris heard a sudden sound in the room.", "1"),
                    ("network", json.dumps(["iris-b"]), "The Ethernet cable lost its link.", "2")])
                source.commit()
            with closing(connect(root / "memory.sqlite3")) as db:
                self.assertEqual(import_responses(db, root / "responses.sqlite3"), 2)
                self.assertEqual(import_responses(db, root / "responses.sqlite3"), 0)
                self.assertFalse(remember(db, "reply:sound", "duplicate"))
                results = meaning_search(db, "What did she hear?", 1)
                self.assertEqual(results[0]["id"], "reply:sound")
                self.assertEqual(results[0]["source_id"], "iris-a")


if __name__ == "__main__":
    unittest.main()
