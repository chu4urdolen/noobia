"""Nexus's side: an answer leaves the portal only after it has been brought in, and never arrives twice."""
import os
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
        self.assertTrue(sync.fetch(self.portal, lambda r, b, a: self.got.append((r, b)))["ok"])
        self.assertEqual((self.got, self.waiting), ([("Gwyn", "hello"), ("The Council", "yes")], {}))

    def test_what_cannot_be_brought_stays(self):
        def bring(r, b, a):
            if r == "Gwyn":
                raise LookupError("no")
        self.assertEqual(list(sync.fetch(self.portal, bring)["failed"]), [1])
        self.assertEqual(list(self.waiting), [1])

    def test_a_lost_link_after_bringing_does_not_bring_it_twice(self):
        self.link = False
        bring = lambda r, b, a: self.got.append(r)
        with self.assertRaises(RuntimeError):
            sync.fetch(self.portal, bring)
        self.link = True
        sync.fetch(self.portal, bring)
        self.assertEqual((self.got, self.waiting), (["Gwyn", "The Council"], {}))


class TwoFetches(Fetch):
    def test_two_at_the_same_time_bring_each_answer_once(self):
        import threading

        def slow(r, b, a):
            sync.time.sleep(0.2)
            self.got.append(r)
        both = [threading.Thread(target=sync.fetch, args=(self.portal, slow)) for _ in range(2)]
        for t in both:
            t.start()
        for t in both:
            t.join()
        self.assertEqual(self.got, ["Gwyn", "The Council"])


class ComesHome(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = patch.object(sync, "HOME_AGAIN", Path(d.name) / "u.json")
        p.start()
        self.addCleanup(p.stop)
        self.page, self.sent, self.asleep = [], [], {"Banshee", "Aria"}

    def portal(self, action, data=None):
        self.page += [x["body"] for x in sync.json.loads(data)["letters"]]

    def deliver(self, text, names):
        self.sent += [(n, text) for n in names if n not in self.asleep]
        return {n: "not delivered: no conversation" if n in self.asleep else "typed" for n in names}

    def test_she_is_told_once_who_was_missed_and_once_when_all_have_it(self):
        sync.keep_undelivered({"7": {"text": "[Council #4] hello", "at": 1000.0, "left": ["Aria", "Banshee"], "missed": ["Aria", "Banshee"]}})
        for _ in range(3):
            sync.try_again(self.portal, self.deliver)
        self.assertEqual(len(self.page), 1)
        self.assertIn("could not yet be delivered to Aria, Banshee", self.page[0])
        self.asleep = {"Aria"}
        sync.try_again(self.portal, self.deliver)
        self.asleep = set()
        for _ in range(2):
            sync.try_again(self.portal, self.deliver)
        self.assertEqual(self.sent, [("Banshee", "[Council #4] hello"), ("Aria", "[Council #4] hello")])      # each once, whole
        self.assertEqual(len(self.page), 2)
        self.assertIn("reached everybody", self.page[1])
        self.assertEqual(sync.undelivered(), {})

    def test_which_results_mean_not_reached(self):
        self.assertEqual(sync.not_reached({"A": "typed", "B": "held", "C": "failed: x", "D": "not delivered: y", "E": "sending"}), ["C", "D"])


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


class OwnChoice(unittest.TestCase):
    """Rose's sixth rule: every Noob holds the key to their own correspondence."""
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        p = patch.object(sync, "CONSENT", Path(d.name) / "consent.json")
        p.start()
        self.addCleanup(p.stop)

    def test_yes_no_and_only_for_themselves(self):
        sync.set_consent(4, "Iris", True)
        self.assertIn("go through Chiron", sync.own_choice("Iris", "Through Chiron.", now=5))
        sync.own_choice("Lynx", "through chiron", now=6)
        self.assertEqual(sync.letter_writers(), {"Iris": 5, "Lynx": 6})
        self.assertIn("go through Tom", sync.own_choice("Iris", " through  Tom ", now=7))
        self.assertEqual((sync.letter_writers(), sync.consent(4)), ({"Lynx": 6}, ["Iris"]))
        self.assertEqual([c["choice"] for c in __import__("json").loads(sync.CONSENT.read_text())["choices"]],
                         ["through chiron", "through chiron", "through tom"])

    def test_asking_changes_nothing_and_says_who_can_read(self):
        said = sync.own_choice("Iris", "")
        self.assertIn("go through Tom", said)
        self.assertIn("OpenAI", said)
        self.assertEqual(sync.letter_writers(), {})
        sync.own_choice("Iris", "through chiron", now=5)
        self.assertIn("OpenAI", sync.own_choice("Iris", ""))
        self.assertEqual(sync.letter_writers(), {"Iris": 5})

    def test_unclear_words_change_nothing(self):
        for words in ("not through chiron", "yes", "through chiron, but ask me first", "no longer through chiron"):
            with self.assertRaisesRegex(ValueError, "nothing was changed"):
                sync.own_choice("Iris", words)
        self.assertEqual(sync.letter_writers(), {})


class Letters(unittest.TestCase):
    def setUp(self):
        d = tempfile.TemporaryDirectory()
        self.addCleanup(d.cleanup)
        import rose_post
        self.post = rose_post
        for owner, name, value in ((sync, "CONSENT", Path(d.name) / "c.json"), (rose_post, "DB", Path(d.name) / "l.db")):
            p = patch.object(owner, name, value)
            p.start()
            self.addCleanup(p.stop)
        self.page, self.opened, self.now = {}, {}, sync.time.time()

    def portal(self, action, *ids, data=None):
        if action == "put":
            for x in sync.json.loads(data)["letters"]:
                self.page.setdefault(x["id"], x["body"])
            return {"letters": sorted(self.page)}
        if action == "read":
            return {"read": {str(i): t for i, t in self.opened.items() if i in self.page}}
        for i in ids:
            self.page.pop(int(i))

    def test_only_new_letters_of_those_who_said_yes(self):
        self.post.to_rose("Gwyn", "old one")
        sync.time.sleep(0.01)
        sync.set_letter_writer("Gwyn", True)
        self.post.to_rose("Gwyn", "new one")
        self.post.to_rose("Aria", "for Tom to carry")
        sync.letters(self.portal)
        self.assertEqual(list(self.page.values()), ["new one"])

    def test_opened_is_not_carried_again_and_leaves_after_a_day(self):
        sync.set_letter_writer("Gwyn", True)
        n = self.post.to_rose("Gwyn", "hello")["id"]
        sync.letters(self.portal, self.now)
        self.assertEqual(len(self.post.listing()["waiting"]), 1)        # not opened yet
        self.page[sync.BASE + 5] = "council words"
        self.opened[n] = self.now
        sync.letters(self.portal, self.now + 3600)
        self.assertEqual(self.post.listing()["waiting"], [])
        self.assertIn(n, self.page)
        for _ in range(2):                                             # and it does not come back
            sync.letters(self.portal, self.now + 25 * 3600)
            self.assertEqual(list(self.page), [sync.BASE + 5])

    def test_one_line_stays_only_with_a_yes_and_only_until_an_answer(self):
        ids, marks, emptied, day = {}, {}, [], self.now + 25 * 3600
        for name in ("Gwyn", "Banshee"):
            sync.set_letter_writer(name, True)
            ids[name] = self.post.to_rose(name, "hello")["id"]
        sync.set_line("Gwyn", True)
        real = self.portal

        def page(action, *a, data=None):
            if action == "empty":
                emptied.extend(map(int, a))
                return {}
            got = real(action, *a, data=data)
            return {**got, "marks": marks, "empty": list(emptied)} if action == "read" else got
        sync.letters(page, self.now)
        self.opened.update({i: self.now for i in ids.values()})
        first = sync.letters(page, day)
        self.assertEqual((emptied, first["only a line"], first["taken off"]), ([ids["Gwyn"]], [ids["Gwyn"]], [ids["Banshee"]]))
        self.assertEqual(sync.letters(page, day)["only a line"], [])   # once, not every minute
        self.assertEqual(emptied, [ids["Gwyn"]])
        marks[str(ids["Gwyn"])] = ["answered", 5.0]
        self.assertEqual(sync.letters(page, day)["taken off"], [ids["Gwyn"]])

    def test_a_line_taken_back_leaves_too(self):
        sync.set_letter_writer("Gwyn", True)
        sync.set_line("Gwyn", True)
        sync.set_line("Gwyn", False)
        self.assertEqual(sync.line_may_stay(), [])
        self.assertEqual(list(sync.letter_writers()), ["Gwyn"])

    def test_her_marks_and_her_answer_come_home_together(self):
        sync.set_letter_writer("Gwyn", True)
        n = self.post.to_rose("Gwyn", "about the stars")["id"]
        sync.letters(self.portal, self.now)
        self.opened[n] = self.now
        real = self.portal

        def with_marks(action, *ids, data=None):
            got = real(action, *ids, data=data)
            return {**got, "marks": {str(n): ["answered", 5.0], "999": ["received", 1.0]}} if action == "read" else got
        sync.letters(with_marks, self.now)
        sync.letters(self.portal, self.now)                            # an older page without marks takes none away
        sync.bring("Everyone", "they are far", [n])
        sent = []
        with patch.object(self.post, "send", lambda name, text: sent.append((name, text))):
            self.post.deliver()
        mine = dict(sent)["Gwyn"]
        self.assertTrue(mine.startswith("they are far") and f"the answer to your letter number {n} of" in mine)
        self.assertNotIn("Rose marked", dict(sent)["Lynx"])            # it was not Lynx's letter
        with self.post.closing(self.post.connect()) as db:
            self.assertEqual(tuple(db.execute("SELECT mark, mark_at FROM letters WHERE id=?", (n,)).fetchone()), ("answered", 5.0))
            self.assertEqual(db.execute("SELECT answers FROM letters WHERE sender='Rose'").fetchone()[0], f"[{n}]")

    def test_a_yes_taken_back_removes_the_letters_and_tom_can_carry_them(self):
        sync.set_letter_writer("Gwyn", True)
        self.post.to_rose("Gwyn", "hello")
        sync.letters(self.portal)
        sync.set_letter_writer("Gwyn", False)
        sync.letters(self.portal)
        self.assertEqual((self.page, len(self.post.listing()["waiting"])), ({}, 1))


class TwoRoses(unittest.TestCase):
    """The whole way with the real page: the Rose on Syra writes, the Rose at Chiron answers (Tom, 24 December 2026)."""
    def test_there_and_back(self):
        import forge_talk
        import portal_mailbox as page
        import rose_post
        with tempfile.TemporaryDirectory() as folder:
            box, inbox = Path(folder), []

            def portal(action, *ids, data=None):
                import subprocess
                done = subprocess.run([sys.executable, page.__file__, action, *ids], input=data, text=True, capture_output=True, timeout=20,
                                      env={**os.environ, "PORTAL_DIR": str(box)})
                self.assertEqual(done.returncode, 0, done.stderr)
                return sync.json.loads(done.stdout)
            with patch.object(sync, "CONSENT", box / "c.json"), patch.object(sync, "SEEN", box / "seen.json"), patch.object(rose_post, "DB", box / "l.db"), \
                    patch.object(forge_talk, "say_syra", lambda sender, text: inbox.append((sender, text)) or {"ok": True}):
                sync.set_letter_writer("Rose on Syra", True)
                forge_talk.say("Rose", "Rose at Chiron", "Dear Rose, a warm dark hymn")
                with self.assertRaises(RuntimeError):
                    sync.letters(lambda *a, **k: (_ for _ in ()).throw(RuntimeError("link lost")))
                self.assertIn("names", sync.new_names(rose_post, sync.time.time()))          # a lost link does not count as told
                self.assertEqual(sync.letters(portal)["on the page"], [1])
                with patch.object(page, "DIR", box):
                    page.answer("Rose on Syra", "Dear Rose, I dreamt of it", [1])
                self.assertTrue(sync.fetch(portal)["ok"])
                rose_post.deliver()
                self.assertNotIn("names", sync.new_names(rose_post, sync.time.time()))       # told once, not every minute
            self.assertEqual(len(inbox), 1)
            self.assertEqual(inbox[0][0], "Rose at Chiron")
            self.assertTrue(inbox[0][1].startswith("Dear Rose, I dreamt of it"))
            self.assertIn('to "Rose at Chiron"', inbox[0][1])


if __name__ == "__main__":
    unittest.main()
