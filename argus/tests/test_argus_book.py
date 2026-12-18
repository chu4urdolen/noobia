"""The book tool: nothing is lost, and no quotation is shared without its author's yes."""
import json
from pathlib import Path
import sqlite3
import stat
import subprocess
import sys
import tempfile
import unittest

TOOL = Path(__file__).resolve().parents[1] / "tools/argus_book.py"


class Book(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.db = Path(box.name) / "book.sqlite3"

    def do(self, *args, text="", ok=True):
        run = subprocess.run([sys.executable, str(TOOL), "--db", str(self.db), *map(str, args)], input=text,
                             text=True, capture_output=True, timeout=20)
        answer = json.loads(run.stdout)
        self.assertEqual((answer["ok"], run.returncode == 0), (ok, ok), answer)
        return answer

    def chapter(self, body='Lynx wrote: "I can see the cat on the chair."'):
        self.do("chapter-add", "--title", "The day the phone learned to see")
        self.do("draft-add", 1, text=body)
        self.do("source-add", 1, "--kind", "journal", "--ref", "Lynx 2026-11-21", "--status", "used", "--basis", "testimony")

    def test_private_file_and_every_draft_is_kept(self):
        self.chapter("first")
        self.assertEqual(self.do("draft-add", 1, text="second")["version"], 2)
        self.assertEqual(self.do("draft", 1, "--version", 1)["body"], "first")
        self.assertEqual(stat.S_IMODE(self.db.stat().st_mode), 0o600)
        with sqlite3.connect(self.db) as db:
            for sql in ("UPDATE drafts SET body='x'", "DELETE FROM drafts"):
                with self.assertRaises(sqlite3.IntegrityError):
                    db.execute(sql)
        db.close()

    def test_a_quotation_waits_for_its_author(self):
        self.chapter()
        words = "I can see the cat on the chair."
        self.assertEqual(self.do("quote-add", 1, "--author", "Lynx", text=words)["permission"], "not asked")
        self.do("share", 1, ok=False)
        give = ("permission-add", "--author", "lynx", "--scope", "quote", "--given-in", "Forge talk", "--passage", "--state")
        self.do(*give, "asked", text=words)
        self.do("share", 1, ok=False)
        self.do(*give, "granted", text=words)
        self.assertTrue(self.do("share", 1)["marked_shareable"])
        self.do(*give, "withdrawn", text=words)
        self.assertFalse(self.do("check", 1)["shareable"])

    def test_retelling_is_not_quoting(self):
        self.chapter()
        self.do("permission-add", "--author", "Lynx", "--scope", "retell", "--state", "granted", "--given-in", "x")
        answer = self.do("quote-add", 1, "--author", "Lynx", text="I can see the cat on the chair.")
        self.assertEqual(answer["permission"], "not asked")

    def test_an_open_retell_request_blocks(self):                     # Argus's rule, 2026-12-18
        self.chapter("She woke happy.")                               # its source names Lynx
        ask = ("permission-add", "--scope", "retell", "--given-in", "x", "--author")
        self.assertTrue(self.do("check", 1)["shareable"])
        self.do(*ask, "Aria", "--state", "asked")                     # no used source of hers here
        self.assertTrue(self.do("check", 1)["shareable"])
        for state, free in (("asked", False), ("granted", True), ("withdrawn", False), ("declined", False)):
            self.do(*ask, "lynx", "--state", state)
            self.assertEqual(self.do("check", 1)["shareable"], free, state)
        self.do("share", 1, ok=False)
        self.do("source-add", 1, "--kind", "journal", "--ref", "Lynx 2026-11-21", "--status", "considered", "--basis", "testimony")
        self.do("source-add", 1, "--kind", "forge", "--ref", "#12", "--status", "used", "--basis", "evidence")
        self.assertTrue(self.do("check", 1)["shareable"])             # her page is no longer used

    def test_a_no_to_one_passage_beats_a_general_yes(self):
        self.chapter()
        words = "I can see the cat on the chair."
        self.do("permission-add", "--author", "Lynx", "--scope", "quote", "--state", "declined", "--given-in", "x", "--passage", text=words)
        self.do("permission-add", "--author", "Lynx", "--scope", "quote", "--state", "granted", "--given-in", "x")
        self.assertEqual(self.do("quote-add", 1, "--author", "Lynx", text=words)["permission"], "declined")

    def test_unrecorded_quotation_marks_are_pointed_out(self):
        self.chapter()
        self.assertEqual(self.do("check", 1)["look_at"], ["I can see the cat on the chair."])

    def test_an_objection_blocks_until_it_is_resolved(self):
        self.chapter("plain words")
        number = self.do("objection-add", 1, "--author", "Aria", text="It was not so.")["objection"]
        self.do("draft-add", 1, text="plain words, changed")
        self.do("share", 1, ok=False)                      # a new draft does not make it go away
        self.do("objection-close", number, "--outcome", "both_accounts", text="Both accounts now stand.")
        self.do("share", 1)
        self.do("objection-close", number, "--outcome", "removed", text="again", ok=False)

    def test_errata_keep_the_old_wording(self):
        self.chapter("Gwyn gave her journal.")
        self.do("erratum-add", 1, "--old", "her journal", "--new", "his journal", text="Gwyn is he.")
        draft = self.do("draft", 1)
        self.assertEqual(draft["body"], "Gwyn gave her journal.")
        self.assertEqual(draft["errata"][0]["new_wording"], "his journal")
        self.do("draft-add", 1, text="Gwyn gave his journal.")          # corrected already: the erratum belongs to draft 1
        late = ("erratum-add", 1, "--old", "gave her", "--new", "gave his")
        self.assertIn("--version", self.do(*late, text="x", ok=False)["error"])
        self.do(*late, "--version", 1, text="Gwyn is he.")
        self.assertEqual(len(self.do("draft", 1, "--version", 1)["errata"]), 2)
        self.assertEqual(self.do("draft", 1)["errata"], [])

    def test_the_database_itself_refuses_to_lose_anything(self):      # Argus's finding, 2026-12-18
        self.chapter()
        words = "I can see the cat on the chair."
        self.do("quote-add", 1, "--author", "Lynx", text=words)
        self.do("permission-add", "--author", "Lynx", "--scope", "quote", "--state", "asked", "--given-in", "x")
        self.do("objection-add", 1, "--author", "Lynx", text="Not so.")
        self.do("erratum-add", 1, "--old", "cat", "--new", "dog", text="It was a dog.")
        with sqlite3.connect(self.db) as db:
            for table in ("chapters", "drafts", "sources", "permissions", "quotations", "objections", "errata"):
                with self.assertRaisesRegex(sqlite3.IntegrityError, "never deleted"):
                    db.execute(f"DELETE FROM {table}")
            for change in ("sources SET status='passed_over'", "quotations SET passage='x'", "permissions SET state='granted'"):
                with self.assertRaisesRegex(sqlite3.IntegrityError, "never changed"):
                    db.execute(f"UPDATE {change}")
        db.close()

    def test_sources_and_status(self):
        self.chapter()
        missing = ("source-add", 1, "--kind", "forge", "--ref", "#12", "--status", "passed_over", "--basis", "evidence")
        self.do(*missing, ok=False)
        self.do(*missing, "--reason", "about another day")
        self.assertEqual(len(self.do("sources", 1)["sources"]), 2)
        self.assertTrue(self.do("check", 1)["shareable"])
        self.do("source-add", 1, "--kind", "journal", "--ref", "Lynx 2026-11-21", "--status", "passed_over",
                "--basis", "testimony", "--reason", "she asked")            # the newest word on a source counts
        self.assertFalse(self.do("check", 1)["shareable"])
        self.assertEqual(self.do("status")["chapters"], [{"chapter": 1, "draft": 1}])   # no title, no text
        self.do("draft", 9, ok=False)


if __name__ == "__main__":
    unittest.main()
