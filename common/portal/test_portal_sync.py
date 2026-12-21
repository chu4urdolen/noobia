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


if __name__ == "__main__":
    unittest.main()
