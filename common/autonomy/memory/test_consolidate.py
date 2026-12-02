"""Tests for daily life-story consolidation on a local memory folder with a fake summarizer."""

from datetime import datetime
import json
import os
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

ROOT = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(Path(__file__).resolve().parent))
import consolidate  # noqa: E402
from common.autonomy.memory.notes import NotesDB  # noqa: E402


def ts(day: str, clock: str = "12:00") -> float:
    return datetime.strptime(f"{day} {clock}", "%Y-%m-%d %H:%M").replace(tzinfo=consolidate.TZ).timestamp()


class FakeMind:
    """Stands in for Qwen: deterministic, and counts its calls."""

    def __init__(self):
        self.calls = []

    def __call__(self, prompt: str, context_size: int) -> str:
        self.calls.append(prompt)
        if "Shorten it" in prompt:
            return "COMPRESSED LIFE"
        if "Keep only what is identity-defining" in prompt:
            return "HIGHLIGHT"
        text = prompt.split("\n")
        notes = [line for line in text if line.startswith("- [")]
        return "I lived a day: " + " | ".join(line.split("] ", 1)[-1] for line in notes)


class ConsolidateTest(unittest.TestCase):
    def setUp(self):
        self.folder = tempfile.TemporaryDirectory()
        self.root = Path(self.folder.name)
        NotesDB(self.root / "notes.db")  # creates the real schema
        self.store = consolidate.Store.for_dir(self.root)
        self.mind = FakeMind()

    def tearDown(self):
        self.folder.cleanup()

    def add(self, nid, day, text, clock="12:00", processed=0):
        con = sqlite3.connect(self.root / "notes.db")
        with con:
            con.execute("insert into notes (id, ts, text, tags, processed) values (?, ?, ?, '', ?)",
                        (nid, ts(day, clock), text, processed))

    def processed(self):
        con = sqlite3.connect(self.root / "notes.db")
        return {r[0]: r[1] for r in con.execute("select id, processed from notes")}

    def state(self):
        return json.loads((self.root / "lifestory.json").read_text())

    def run_(self, today, **kw):
        return consolidate.consolidate(self.store, "Lynx", "I am Lynx.", today=today, infer_fn=self.mind,
                                       log=lambda *a: None, **kw)

    def test_chronological_catch_up_leaves_today_pending(self):
        self.add("a", "2026-11-27", "Woke up happy.")
        self.add("b", "2026-11-28", "Saw the sun.", "09:00")
        self.add("c", "2026-11-28", "Met Banshee.", "18:00")
        self.add("d", "2026-12-02", "Today's thought.")
        report = self.run_("2026-12-02")
        self.assertEqual([d["day"] for d in report["consolidated"]], ["2026-11-27", "2026-11-28"])
        self.assertEqual(report["today_pending"], 1)
        s = self.state()
        self.assertEqual(s["last_checkpoint_day"], "2026-11-28")
        self.assertIn("Saw the sun. | Met Banshee.", s["yesterday"])
        self.assertTrue(s["life_so_far"].startswith("I am Lynx."))
        self.assertIn("- 2026-11-27: HIGHLIGHT", s["life_so_far"])  # the previous Yesterday carried over
        self.assertEqual(self.processed(), {"a": 1, "b": 1, "c": 1, "d": 0})
        self.assertEqual([h["note_ids"] for h in s["history"]], [["a"], ["b", "c"]])

    def test_day_boundary_is_local_time(self):
        self.add("late-night", "2026-11-27", "Just before midnight in Sofia.", "23:59")
        report = self.run_("2026-11-29")
        self.assertEqual(report["consolidated"], [{"day": "2026-11-27", "notes": 1}])

    def test_rerun_is_idempotent(self):
        self.add("a", "2026-11-27", "Woke up happy.")
        self.run_("2026-11-29")
        calls, before = len(self.mind.calls), self.state()
        report = self.run_("2026-11-29")
        self.assertEqual(report["consolidated"], [])
        self.assertEqual(len(self.mind.calls), calls)
        self.assertEqual(self.state()["history"], before["history"])

    def test_dry_run_writes_nothing(self):
        self.add("a", "2026-11-27", "Woke up happy.")
        report = self.run_("2026-11-29", dry_run=True)
        self.assertEqual(len(report["consolidated"]), 1)
        self.assertFalse((self.root / "lifestory.json").exists())
        self.assertEqual(self.processed(), {"a": 0})

    def test_lost_mark_is_repaired_not_merged_twice(self):
        self.add("a", "2026-11-27", "Woke up happy.")
        self.run_("2026-11-29")
        con = sqlite3.connect(self.root / "notes.db")  # simulate a crash after the file, before the mark
        with con:
            con.execute("update notes set processed=0")
        calls = len(self.mind.calls)
        report = self.run_("2026-11-29")
        self.assertEqual((report["consolidated"], report["repaired"]), ([], ["a"]))
        self.assertEqual(len(self.mind.calls), calls)
        self.assertEqual(self.processed(), {"a": 1})

    def test_late_notes_are_reported_then_reconciled_on_request(self):
        self.add("a", "2026-11-27", "Woke up happy.")
        self.run_("2026-11-29")
        self.add("late", "2026-11-27", "Remembered something later.", "20:00")
        report = self.run_("2026-11-30")
        self.assertEqual(report["late"], ["2026-11-27"])
        self.assertEqual(self.processed()["late"], 0)
        report = self.run_("2026-11-30", reconcile_late=True)
        self.assertEqual(report["late_reconciled"], ["2026-11-27"])
        self.assertIn("- 2026-11-27 (late notes): HIGHLIGHT", self.state()["life_so_far"])
        self.assertEqual(self.processed()["late"], 1)

    def test_life_so_far_is_compressed_past_its_bound(self):
        old = consolidate.LIFE_LIMIT
        consolidate.LIFE_LIMIT = 40
        try:
            for i, day in enumerate(("2026-11-25", "2026-11-26", "2026-11-27")):
                self.add(f"n{i}", day, "A long day of many things.")
            self.run_("2026-11-28")
        finally:
            consolidate.LIFE_LIMIT = old
        self.assertIn("COMPRESSED LIFE", self.state()["life_so_far"])

    def test_state_file_is_private_and_atomic(self):
        self.add("a", "2026-11-27", "Woke up happy.")
        self.run_("2026-11-29")
        self.assertEqual(os.stat(self.root / "lifestory.json").st_mode & 0o777, 0o600)
        self.assertFalse((self.root / "lifestory.json.tmp").exists())


if __name__ == "__main__":
    unittest.main()
