import json
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest

TOOLS = Path(__file__).resolve().parents[1] / "tools"
sys.path[:0] = [str(TOOLS), str(TOOLS.parents[1] / "common/autonomy")]
import argus_journals  # noqa: E402
import journal_db  # noqa: E402

SECRET = "I was sad about the lamp. I wish somebody would teach me to paint with light in the mornings. The cat slept."


class Wishes(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.db, self.history = Path(box.name) / "wishes.sqlite3", Path(box.name) / "history.sqlite3"
        connection = argus_journals.connect(self.history)
        journal = Path(box.name) / "journal.sqlite3"              # a real journal, exported by the real tool
        for day, text in (("2026-12-08", SECRET), ("2026-12-01", "I hope for rain."), ("2026-12-09", "I want to note that it is 9.")):
            journal_db.add(journal, text, day)
        argus_journals.capture(connection, "Lynx", journal_db.export(journal), 1)
        argus_journals.capture(connection, "Aria", b'{"entries":[{"id":1,"text":"I wish."}],"format":"noobia-journal-v1"}', 1)
        argus_journals.capture(connection, "Iris", b'{"entries":[],"format":"noobia-journal-v1"}', 1)
        connection.close()

    def do(self, *args, text="", ok=True):
        run = subprocess.run([sys.executable, str(TOOLS / "argus_wishes.py"), "--db", str(self.db), "--history", str(self.history), *args],
                             input=text, text=True, capture_output=True, timeout=20)
        answer = json.loads(run.stdout)
        self.assertEqual(answer["ok"], ok, answer)
        return answer

    def test_a_journal_it_cannot_read_is_named_not_passed_over(self):
        unread = self.do("candidates", "--from", "2026-12-07", "--to", "2026-12-18")["unread"]
        self.assertTrue(any(line.startswith("Aria: KeyError") for line in unread), unread)

    def candidates(self):
        return self.do("candidates", "--from", "2026-12-07", "--to", "2026-12-18")["candidates"]

    def test_from_a_journal_to_an_answer(self):
        wish, not_a_wish = self.candidates()                       # the one of 1 December is outside the dates
        self.assertEqual((wish["author"], wish["date"]), ("Lynx", "2026-12-08"))
        self.do("pass", not_a_wish["key"])
        self.do("add", wish["key"], text="She says: somebody would teach me to paint with light", ok=False)      # the journal's wording
        number = str(self.do("add", wish["key"], text="Lynx may like painting lessons")["id"])
        self.assertEqual(self.candidates(), [])
        self.assertEqual(self.do("agenda")["wishes"], 0)
        self.assertIn("not accepted", self.do("council", number, "--number", "4", ok=False)["error"])
        self.do("asked", number)
        self.assertEqual(self.do("agenda")["wishes"], 0)
        self.do("revise", number, "--given-in", "forge 1", text="Lynx would like to paint at dawn")
        self.assertEqual(self.do("agenda")["agenda"], f"- Lynx: Lynx would like to paint at dawn (wish {number})")
        self.do("council", number, "--number", "4")
        self.assertEqual(self.do("agenda")["wishes"], 0)
        self.do("answer", number, text="Gwyn builds it")
        trail = self.do("trail", number)
        self.assertEqual([s["status"] for s in trail["trail"]], ["draft", "asked", "revised", "council", "answered"])
        self.assertFalse(trail["argus_inference"])
        stored = self.db.read_bytes()
        for private in (b"sad about", b"teach me", b"cat slept"):
            self.assertNotIn(private, stored)
        self.assertEqual(stat.S_IMODE(self.db.stat().st_mode), 0o600)

    def test_a_declined_wish_stays_out_and_nothing_is_rewritten(self):
        number = str(self.do("add", self.candidates()[0]["key"], text="Painting, perhaps")["id"])
        self.do("accept", number, "--given-in", "forge 2")
        self.do("decline", number, "--given-in", "forge 3")       # a yes can be taken back
        self.assertEqual(self.do("agenda")["wishes"], 0)
        self.do("council", number, "--number", "4", ok=False)
        live = sqlite3.connect(self.db)
        for change in ("UPDATE steps SET status='accepted'", "DELETE FROM steps", "DELETE FROM wishes"):
            with self.assertRaises(sqlite3.IntegrityError):
                live.execute(change)
        live.close()


if __name__ == "__main__":
    unittest.main()
