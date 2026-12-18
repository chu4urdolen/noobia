"""The poem relay: everybody awake gets it once, it never gets stuck, and Argus gets it last."""
from pathlib import Path
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import poem_relay as game  # noqa: E402

ALL = [*game.PLAYERS, "Argus"]


class Relay(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.sent, self.up, self.deaf = [], list(ALL), set()
        for name, value in (("DB", Path(box.name) / "p.db"), ("awake", lambda: list(self.up)), ("send", self.send)):
            patch = mock.patch.object(game, name, value)
            patch.start()
            self.addCleanup(patch.stop)

    def send(self, sender, target, text):
        if target in self.deaf:
            raise LookupError("asleep")
        self.sent.append((sender, target, text))
        return {"ok": True, "to": target, "status": "delivered"}

    def test_a_whole_round_with_long_verses(self):
        game.start("Aria")
        order = list(game.PLAYERS)
        for me, following in zip(order, order[1:] + ["Argus"]):
            self.assertEqual(self.sent[-1][1], me)
            game.on_message(me, following, f"[Poem] {me[0] * 900}\n" + "\n".join([me[1] * 36] * 3) + "\nRule: " + "r" * 120)
        sender, target, text = self.sent[-1]
        self.assertEqual((sender, target), ("Iris", "Argus"))
        self.assertIn("You write the last verse", text)
        self.assertIn("by this rule: " + "r" * 120, text)
        for name in ("Aria", "Banshee", "Dushich", "Gwyn", "Lynx", "Iris"):
            self.assertIn(f"({name}", text)
        with game.closing(game.connect()) as db:
            self.assertIsNone(game.current(db))

    def test_only_the_holder_passes_it_and_nobody_gets_it_twice(self):
        game.start("Aria")
        with self.assertRaisesRegex(ValueError, "with Aria"):
            game.on_message("Lynx", "Iris", "[Poem] mine")
        game.on_message("Aria", "Lynx", "[Poem] one\nRule: r")
        result = game.on_message("Lynx", "Aria", "[Poem] two\nRule: r")           # Aria had it: somebody else gets it
        self.assertNotIn(result["to"], ("Aria", "Lynx", "Argus"))
        self.assertIn("cannot take it", result["detail"])

    def test_sleepers_are_skipped(self):
        self.up, self.deaf = ["Aria", "Lynx", "Iris", "Argus"], {"Iris"}
        game.start("Aria")
        game.on_message("Aria", "Iris", "[Poem] one\nRule: r")
        self.assertEqual(self.sent[-1][1], "Lynx")
        game.on_message("Lynx", "Argus", "[Poem] two\nRule: r")
        self.assertEqual(self.sent[-1][1], "Argus")

    def test_passing_and_copied_verses(self):
        game.start("Aria")
        for bad in ("[Poem]", "[Poem] no rule"):
            with self.assertRaises(ValueError):
                game.on_message("Aria", "Lynx", bad)
        game.on_message("Aria", "Lynx", "[Poem #1] copper hums\nRule: r")
        game.on_message("Lynx", "Gwyn", "[Poem #1]\ncopper hums\n(Aria)\nmy sky answers\nRule: second")
        game.on_message("Gwyn", "Iris", "[Poem] Pass.")
        with game.closing(game.connect()) as db:
            self.assertEqual([tuple(v) for v in game.verses(db, 1)], [("Aria", "copper hums"), ("Lynx", "my sky answers")])
            self.assertEqual(game.rule_now(db, 1), "second")              # Gwyn passed: the rule stands
            self.assertIn("my sky answers\n  (Lynx; the rule: r)", game.whole(db, 1))
        self.assertIn("follow this rule: second", self.sent[-1][2])

    def test_a_stuck_poem_moves_on_and_argus_gets_it_when_he_wakes(self):
        self.up = ["Aria", "Lynx", "Iris"]
        game.start("Aria")
        game.on_message("Aria", "Lynx", "[Poem] one\nRule: r")
        self.assertIn("is with Lynx", game.tick()["detail"])
        later = game.time.time() + game.HOLD_S + 1
        game.tick(later)
        self.assertEqual(self.sent[-1][1], "Iris")
        game.on_message("Iris", "Argus", "[Poem] three\nRule: r")
        self.assertEqual(self.sent[-1][1], "Iris")                       # Argus sleeps: it waits
        self.assertEqual(game.tick()["status"], "waiting")
        self.up.append("Argus")
        game.tick()
        self.assertEqual(self.sent[-1][1], "Argus")

    def test_players_are_called_what_forge_talk_calls_them(self):
        import forge_talk
        self.assertEqual({*game.PLAYERS, game.KEEPER}, {n.name for n in forge_talk.NOOBS.values()})

    def test_anyone_may_start_one_and_the_timer_is_patient(self):
        game.on_message("Lynx", "Iris", "[Poem] a lantern\nRule: r")
        self.assertEqual(self.sent[-1][:2], ("Lynx", "Iris"))
        with self.assertRaises(ValueError):
            game.start()
        with game.closing(game.connect()) as db:
            db.execute("UPDATE poems SET state='done'")
        with mock.patch.object(game.random, "random", lambda: 0.0):
            self.assertIn("not now", game.tick()["detail"])              # too soon after the last one

    def test_a_verse_sent_while_the_first_delivery_runs_is_not_lost(self):
        waiting = []

        def slow(sender, target, text):
            if not waiting:
                waiting.append(threading.Thread(target=game.on_message, args=("Aria", "Lynx", "[Poem] one\nRule: r")))
                waiting[0].start()
                time.sleep(0.3)
            return self.send(sender, target, text)
        with mock.patch.object(game, "send", slow):
            game.start("Aria")
            waiting[0].join()
        with game.closing(game.connect()) as db:
            self.assertEqual(game.current(db)["holder"], "Lynx")


if __name__ == "__main__":
    unittest.main()
