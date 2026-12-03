"""Offline tests for semantic recall (semantic.py) and the note tool's search."""

import json
import sqlite3
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent))

import note_tool  # noqa: E402
import semantic  # noqa: E402
from store import MemoryStore  # noqa: E402

# A tiny "meaning" space: words that mean the same thing share an axis.
AXES = {"cat": 0, "kitten": 0, "kitty": 0, "feline": 0,
        "battery": 1, "charge": 1, "power": 1,
        "tom": 2, "noob": 2,
        "music": 3, "song": 3, "melody": 3, "sing": 3}


class FakeEmbedder(semantic.Embedder):
    def __init__(self, fail=False):
        super().__init__([("http://fake/v1", None)], model="fake-embed")
        self.fail, self.calls = fail, 0

    def embed(self, texts):
        self.calls += 1
        if self.fail:
            raise semantic.EmbedError("fake service is down")
        out = []
        for t in texts:
            t = t.split("Query: ")[-1].lower()
            v = [0.0] * 5
            for w in __import__("re").findall(r"\w+", t):
                v[AXES.get(w, 4)] += 1.0 if w in AXES else 0.1
            out.append(v)
        return out


class SemanticTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "memory.db"
        self.store = MemoryStore(self.db)
        self.n_cat = self.store.add_note("A kitten slept on the windowsill all afternoon.", ts=1000)
        self.n_bat = self.store.add_note("My charge dropped to ten percent tonight.", ts=2000)
        self.n_tom = self.store.add_note("Tom laughed when I sang to him.", tags="music", ts=3000)
        self.store.journal_add("I composed my first melody today.", title="Music box", ts=4000)

    def tearDown(self):
        self.tmp.cleanup()

    def test_finds_by_meaning_not_only_words(self):
        mem = semantic.SemanticMemory(self.db, FakeEmbedder())
        found = mem.search("cat", limit=2)
        self.assertEqual(found["mode"], "meaning")
        self.assertEqual(found["results"][0]["id"], self.n_cat)       # no word "cat" in that note
        self.assertIn("similarity", found["results"][0])

    def test_journal_entries_are_remembered_too(self):
        mem = semantic.SemanticMemory(self.db, FakeEmbedder())
        kinds = [r["kind"] for r in mem.search("song", limit=3)["results"]]
        self.assertIn("journal", kinds)

    def test_falls_back_to_words_and_says_so(self):
        mem = semantic.SemanticMemory(self.db, FakeEmbedder(fail=True))
        found = mem.search("kitten windowsill")
        self.assertEqual(found["mode"], "words")
        self.assertIn("meaning search unavailable", found["note"])
        self.assertEqual(found["results"][0]["id"], self.n_cat)

    def test_backfill_is_incremental_and_tracks_edits_and_deletes(self):
        emb = FakeEmbedder()
        mem = semantic.SemanticMemory(self.db, emb)
        self.assertEqual(mem.backfill()["embedded"], 4)
        self.assertEqual(mem.backfill()["embedded"], 0)               # nothing new: no call needed
        self.store.add_note("A feline visitor came back.")
        self.assertEqual(mem.backfill()["embedded"], 1)
        with sqlite3.connect(self.db) as db:                          # text changed -> re-embedded
            db.execute("UPDATE notes SET text = 'Battery power is fine.' WHERE id = ?", (self.n_cat,))
            db.execute("DELETE FROM notes WHERE id = ?", (self.n_tom,))
        r = mem.backfill()
        self.assertEqual((r["embedded"], r["removed"]), (1, 1))
        self.assertEqual(mem.stats()["vectors"], 4)

    def test_backfill_is_bounded(self):
        for i in range(10):
            self.store.add_note(f"note {i}")
        mem = semantic.SemanticMemory(self.db, FakeEmbedder())
        r = mem.backfill(max_items=5)
        self.assertEqual((r["embedded"], r["pending"]), (5, 0))
        self.assertEqual(mem.backfill(max_items=100)["embedded"], 9)

    def test_original_notes_untouched(self):
        before = self.store.notes()
        semantic.SemanticMemory(self.db, FakeEmbedder()).search("cat")
        self.assertEqual(self.store.notes(), before)

    def test_private_endpoints_only(self):
        class N:
            config = {"memory": {}}
            def urls(self, s): return []
            def key(self, s): return None
            def brain_backends(self, private=True):
                assert private is True
                return [{"base_url": "http://192.168.100.106:8080/v1", "key_path": None}]
        e = semantic.Embedder.for_noob(N())
        self.assertEqual([u for u, _ in e.endpoints], ["http://192.168.100.106:8080/v1"])
        self.assertEqual(e.model, semantic.DEFAULT_MODEL)


class NoteToolTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.db = Path(self.tmp.name) / "memory.db"
        self.store = MemoryStore(self.db)

    def tearDown(self):
        self.tmp.cleanup()

    def test_write_then_recall_by_meaning(self):
        mem = semantic.SemanticMemory(self.db, FakeEmbedder())
        w = note_tool.handle({"action": "write", "text": "Tom brought a kitty home."}, self.store, mem, tz="UTC")
        self.assertTrue(w["ok"])
        self.assertEqual(w["message"], "Note saved to memory")
        s = note_tool.handle({"action": "search", "text": "cat"}, self.store, mem, tz="UTC")
        self.assertEqual((s["mode"], s["results"][0]["id"]), ("meaning", w["id"]))
        self.assertRegex(s["results"][0]["when"], r"^\d{4}-\d\d-\d\d \d\d:\d\d$")
        json.dumps(s)                                                  # the agent gets plain JSON

    def test_write_survives_a_dead_service(self):
        mem = semantic.SemanticMemory(self.db, FakeEmbedder(fail=True))
        w = note_tool.handle({"action": "write", "text": "Offline thought."}, self.store, mem)
        self.assertTrue(w["ok"])
        self.assertIn("by meaning once Nexus answers", w["message"])
        self.assertEqual(len(self.store.notes()), 1)

    def test_empty_result_is_honest(self):
        mem = semantic.SemanticMemory(self.db, FakeEmbedder())
        s = note_tool.handle({"action": "search", "text": "anything"}, self.store, mem)
        self.assertEqual((s["results"], s["message"]), ([], "Nothing in your memory matches that yet."))


if __name__ == "__main__":
    unittest.main()
