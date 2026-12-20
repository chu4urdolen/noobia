from contextlib import closing
from pathlib import Path
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import commission  # noqa: E402


class CommissionTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.db = commission.connect(Path(tmp.name) / "c.sqlite3")
        self.addCleanup(self.db.close)

    def test_seven_questions_in_roses_words(self):
        self.assertEqual(len(commission.QUESTIONS), 7)
        self.assertIn("What would you like to perceive?", commission.QUESTIONS.values())

    def test_revision_keeps_the_old_answer(self):
        commission.answer(self.db, "iris", "perceive", "Light and faces.", "Iris")
        second = commission.answer(self.db, "Iris", "perceive", "Light, faces and birdsong.", "Iris", via="forge-say")
        self.assertEqual(second["revision"], 2)
        now = commission.show(self.db, "Iris")["answers"]["perceive"]
        self.assertEqual(now["answer"], "Light, faces and birdsong.")
        self.assertEqual(now["revisions"], 2)
        old = [r["answer"] for r in commission.history(self.db, "Iris", "perceive")["revisions"]]
        self.assertEqual(old, ["Light and faces.", "Light, faces and birdsong."])

    def test_only_the_noob_answers_for_themselves(self):
        with self.assertRaisesRegex(ValueError, "only Lynx answers for Lynx"):
            commission.answer(self.db, "Lynx", "control", "Everything.", "Gwyn")

    def test_unanswered_is_listed_so_tools_ask_first(self):
        commission.answer(self.db, "Argus", "remember", "Everything, with sources.", "Argus")
        state = commission.show(self.db, "Argus")
        self.assertEqual(len(state["unanswered"]), 6)
        self.assertNotIn("remember", state["unanswered"])

    def test_nothing_is_overwritten_or_deleted(self):
        commission.answer(self.db, "Rose", "consult", "Anything that touches another's body.", "Rose")
        with self.assertRaises(sqlite3.DatabaseError):
            with self.db:
                self.db.execute("UPDATE answers SET answer='x'")
        with self.assertRaises(sqlite3.DatabaseError):
            with self.db:
                self.db.execute("DELETE FROM answers")

    def test_long_answers_are_never_cut(self):
        text = "a" * 50_000
        commission.answer(self.db, "Lynx", "interrupt", text, "Lynx")
        self.assertEqual(commission.show(self.db, "Lynx")["answers"]["interrupt"]["answer"], text)

    def test_unknown_question_is_a_clear_error(self):
        with self.assertRaisesRegex(ValueError, "keys: perceive"):
            commission.answer(self.db, "Lynx", "favourite_colour", "blue", "Lynx")


if __name__ == "__main__":
    unittest.main()
