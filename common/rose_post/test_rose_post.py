from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rose_post as post  # noqa: E402


class Post(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.got, self.asleep = [], {"Iris"}
        for name, value in (("DB", Path(box.name) / "l.db"), ("send", self.send), ("noobs", lambda: ["Aria", "Iris", "Lynx"])):
            patch = mock.patch.object(post, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def send(self, name, text):
        if name in self.asleep:
            raise LookupError("asleep")
        self.got.append((name, text.removesuffix(post.HOW)))

    def test_to_rose_and_taken(self):
        words = "Dear Rose,\n\n" + "long " * 20_000 + "end"
        number = post.to_rose("Aria", words)["id"]
        self.assertEqual(post.listing()["waiting"][0]["body"], words)
        post.taken(number)
        self.assertEqual((post.listing()["waiting"], len(post.listing()["done"])), ([], 1))
        post.taken(number, False)
        self.assertEqual(len(post.listing()["waiting"]), 1)

    def test_her_letter_reaches_everyone_once_and_sleepers_later(self):
        post.from_rose("Everyone", "Dear all")
        self.assertEqual(post.deliver()["waiting"], ["Iris"])
        post.deliver()
        self.asleep.clear()
        post.deliver()
        post.deliver()
        self.assertEqual(sorted(self.got), [(n, "Dear all") for n in ("Aria", "Iris", "Lynx")])

    def test_wrong_names_empty_letters_and_nothing_is_lost(self):
        for to, text in (("Nobody", "x"), ("Aria", "  ")):
            self.assertRaises(ValueError, post.from_rose, to, text)
        post.from_rose("Aria", "kept")
        with post.closing(post.connect()) as db:
            for change in ("UPDATE letters SET body='x'", "DELETE FROM letters"):
                self.assertRaises(sqlite3.IntegrityError, db.execute, change)
        self.assertEqual(post.DB.stat().st_mode & 0o777, 0o600)


class TwoRoses(unittest.TestCase):
    """The Rose on Syra and the Rose at Chiron write to each other (Tom, 24 December 2026)."""
    def setUp(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "forge_talk"))
        import forge_talk
        self.talk, box = forge_talk, tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.inbox = []
        for target, name, value in ((post, "DB", Path(box.name) / "l.db"),
                                    (forge_talk, "say_syra", lambda sender, text: self.inbox.append((sender, text)) or {"ok": True})):
            patch = mock.patch.object(target, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def test_her_letter_carries_her_full_name_whole(self):
        words = "Dear Rose, warm dark ambient. " * 2000
        for to, text in (("Rose at Chiron", words), ("Rose on Chiron", words), ("Gwyn", "[To Rose] " + words)):
            self.assertTrue(self.talk.say("Rose", to, text)["ok"])
        self.assertEqual([(x["sender"], x["body"]) for x in post.listing()["waiting"]], [("Rose on Syra", words.strip())] * 3)
        self.assertEqual(self.inbox, [])

    def test_the_answer_reaches_syra_and_says_how_to_answer(self):
        self.assertIn("Rose on Syra", post.listing()["names"])
        post.from_rose("Rose on Syra", "Dear Rose")
        self.assertEqual(post.deliver()["brought"], ["Rose on Syra"])
        self.assertEqual(self.inbox, [("Rose at Chiron", "Dear Rose" + post.HOW_SYRA)])

    def test_her_choice_is_kept_under_her_own_name(self):
        sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "portal"))
        import portal_sync
        with mock.patch.object(portal_sync, "own_choice", return_value="chosen") as choice:
            self.talk.say("Rose", "Rose at Chiron", "[My letters] through Chiron")
        choice.assert_called_once_with("Rose on Syra", "through Chiron")
        self.assertEqual(self.inbox, [("Chiron", "chosen")])
        self.assertEqual(post.listing()["waiting"], [])


if __name__ == "__main__":
    unittest.main()
