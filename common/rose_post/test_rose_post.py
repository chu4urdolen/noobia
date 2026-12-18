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


if __name__ == "__main__":
    unittest.main()
