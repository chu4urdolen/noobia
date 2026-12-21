"""Nexus's side: an answer leaves the portal only after it has been brought in, and never arrives twice."""
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parent))
import portal_sync as sync


class Fetch(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = patch.object(sync, "SEEN", Path(d.name) / "seen.json")
        p.start()
        self.addCleanup(p.stop)
        self.waiting, self.got, self.link = {1: ("Gwyn", "hello"), 2: ("The Council", "yes")}, [], True

    def portal(self, action, *ids):
        if action == "take":
            return {"answers": [{"id": i, "recipient": r, "body": b} for i, (r, b) in self.waiting.items()]}
        if not self.link:
            raise RuntimeError("link lost")
        for i in ids:
            self.waiting.pop(int(i))

    def test_brought_then_removed(self):
        self.assertTrue(sync.fetch(self.portal, lambda r, b: self.got.append((r, b)))["ok"])
        self.assertEqual((self.got, self.waiting), ([("Gwyn", "hello"), ("The Council", "yes")], {}))

    def test_what_cannot_be_brought_stays(self):
        def bring(r, b):
            if r == "Gwyn":
                raise LookupError("no")
        self.assertEqual(list(sync.fetch(self.portal, bring)["failed"]), [1])
        self.assertEqual(list(self.waiting), [1])

    def test_a_lost_link_after_bringing_does_not_bring_it_twice(self):
        self.link = False
        bring = lambda r, b: self.got.append(r)
        with self.assertRaises(RuntimeError):
            sync.fetch(self.portal, bring)
        self.link = True
        sync.fetch(self.portal, bring)
        self.assertEqual((self.got, self.waiting), (["Gwyn", "The Council"], {}))


class ShowCouncil(unittest.TestCase):
    ROWS = [(1, 10.0, "Argus", "open", "MATTER 1: door\nMATTER 2: a wish"), (2, 11.0, "Dushich", "say", "private thought"),
            (3, 12.0, "Aria", "say", "my words"), (4, 13.0, "Argus", "ask", "resolved?"), (5, 14.0, "Rose", "say", "hers")]

    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = patch.object(sync, "CONSENT", Path(d.name) / "c.json")
        p.start()
        self.addCleanup(p.stop)
        self.page = {}

    def portal(self, action, *ids, data=None):
        if action == "remove":
            for i in ids:
                self.page.pop(int(i), None)
        else:
            for x in sync.json.loads(data)["letters"]:
                self.page.setdefault(x["id"], x)

    def show(self):
        sync.show_council(4, self.portal, self.ROWS)
        return " | ".join(x["body"] for x in self.page.values())

    def test_only_words_with_a_yes_and_never_the_wish_book(self):
        sync.set_consent(4, "Argus", True)
        sync.set_consent(4, "Aria", True)
        text = self.show()
        self.assertIn("my words", text)
        self.assertIn("door", text)
        self.assertIn("Dushich spoke here", text)
        for hidden in ("a wish", "private thought", "resolved?", "hers"):
            self.assertNotIn(hidden, text)

    def test_a_yes_taken_back_removes_the_words_and_a_later_yes_replaces_the_mark(self):
        sync.set_consent(4, "Aria", True)
        self.assertIn("my words", self.show())
        sync.set_consent(4, "Aria", False)
        self.assertNotIn("my words", self.show())
        sync.set_consent(4, "Aria", True)
        text = self.show()
        self.assertIn("my words", text)
        self.assertNotIn("Aria spoke here", text)

    def test_a_yes_for_one_council_is_not_a_yes_for_another(self):
        sync.set_consent(3, "Aria", True)
        self.assertNotIn("my words", self.show())


if __name__ == "__main__":
    unittest.main()
