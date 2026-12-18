from contextlib import closing
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
sys.path.insert(1, str(Path(__file__).resolve().parents[1] / "forge_talk"))
import nexus_power_watch as power  # noqa: E402


class PowerWatch(unittest.TestCase):
    def setUp(self):
        box = tempfile.TemporaryDirectory()
        self.addCleanup(box.cleanup)
        self.path = Path(box.name) / "power.db"
        self.db = power.connect(self.path)
        self.addCleanup(self.db.close)

    def watcher(self):
        return power.Watch(self.db, 750, gpu=lambda: 399.0, programs=lambda: "python3 90%")

    def test_percent_of_the_ups_to_watts(self):
        self.assertEqual((power.watts({"load": 41}), power.watts({"load": 42}), power.watts({})), (738, 756, None))

    def test_one_episode_with_its_peak_and_its_length(self):
        w = self.watcher()
        lines = [w.reading(t, x) for t, x in ((0, 738), (10, 750), (20, 756), (30, 810), (40, 774), (50, 700), (70, None), (80, 756), (100, 700), (139, 700), (141, 700))]
        self.assertEqual([i for i, line in enumerate(lines) if line], [2, 10])
        episodes = power.summary(path=self.path)["episodes"]
        self.assertEqual([(e["began"], e["ended"], e["peak_w"], e["gpu_w"]) for e in episodes], [(20, 80, 810, 399.0)])
        w.reading(300, 756)
        self.assertEqual(power.summary(path=self.path)["times"], 2)

    def test_it_is_written_down_before_a_power_off_and_closed_afterwards(self):
        self.watcher().reading(20, 900)
        with closing(power.connect(self.path)) as after:         # nothing was closed properly
            self.assertEqual(after.execute("SELECT peak_w, ended FROM over").fetchone()[:], (900, None))
            power.Watch(after, 750)
        self.assertEqual(power.summary(path=self.path)["episodes"][0]["ended"], 20)

    def test_reading_never_creates_the_database(self):
        missing = self.path.with_name("none.db")
        self.assertEqual(power.summary(path=missing)["times"], 0)
        self.assertFalse(missing.exists())

    def outage(self, readings):
        told = []
        watcher = power.Outage(told.append)
        for now, st, bat in readings:
            watcher.reading(now, {"st": st, "bat": bat} if st else {})
        return told

    def test_a_power_cut_is_told_once_then_the_last_call_then_the_end(self):
        told = self.outage([(0, "OL", 100), (2, "OB", 95), (8, "OB", 90), (12, "OB", 88), (14, None, None), (60, "OB DISCHRG", 60),
                            (90, "OB LB", 35), (94, "OB", 33), (100, "OL CHRG", 20), (130, "OB", 25), (140, "OL", 30), (190, "OL", 40), (201, "OL", 40),
                            (400, "OL", 60), (500, "OB", 60), (511, "OB", 59)])
        self.assertEqual(told, [power.OUT, power.LOW, power.BACK, power.OUT])

    def test_a_flicker_is_not_told_and_a_low_percentage_counts_as_low(self):
        self.assertEqual(self.outage([(0, "OL", 100), (2, "OB", 95), (9, "OL", 100), (30, "OB", 95), (38, "OL", 99), (200, "OL", 100)]), [])
        self.assertEqual(self.outage([(0, "OB", 30), (10, "OB", 30), (12, "OB", 20)]), [power.LOW])

    def teller(self, code):
        """code(name, words, try) -> exit code, or None for one that never ends."""
        tries, lines = [], []

        def start(name, words):
            tries.append((name, words))
            answer = code(name, words, tries.count((name, words)))
            return mock.Mock(poll=lambda: answer, communicate=lambda: ("a result", None))
        return power.Teller(start, lines.append), tries, lines

    def test_only_those_it_failed_for_get_it_again_and_not_forever(self):
        teller, tries, lines = self.teller(lambda name, words, n: {"Iris": 1 if n < 3 else 0, "Argus": 3, "Lynx": None}.get(name, 0))
        teller.tell("out")
        for now in range(0, 600, 2):
            teller.step(now)
        self.assertEqual({n: tries.count((n, "out")) for n in power.NOOBS},
                         {"Aria": 1, "Banshee": 1, "Gwyn": 1, "Dushich": 1, "Iris": 3, "Argus": 4, "Lynx": 4})
        self.assertEqual(sum(x.startswith("told ") for x in lines), 5)
        self.assertEqual([x for x in lines if "Argus" in x][-1], "NOT told Argus (try 4 of 4, exit 3): a result")
        self.assertIn("NOT told Lynx (try 1 of 4, exit None), trying again: no result within 60 s", lines)
        self.assertEqual((teller.running, teller.waiting), ([], {}))

    def test_a_newer_message_ends_the_retries_of_the_older(self):
        teller, tries, _ = self.teller(lambda name, words, n: 1 if words == "out" else 0)
        teller.tell("out")
        teller.step(0), teller.step(2)
        teller.tell("low")
        for now in range(4, 100, 2):
            teller.step(now)
        self.assertEqual({tries.count((n, w)) for n in power.NOOBS for w in ("out", "low")}, {1})

    def test_lynx_and_iris_hear_that_this_is_their_moment_to_finish(self):
        teller, tries, _ = self.teller(lambda *_: 0)
        for words in (power.OUT, power.BACK):
            teller.tell(words)
            teller.step(0)
        self.assertEqual({n for n, w in tries if w == power.OUT + power.FINISH}, {"Lynx", "Iris"})
        self.assertEqual({n for n, w in tries if f"nexus-power ready --by {n}." in w}, set(power.ON_NEXUS))
        self.assertIn("nexus-power shutdown --by Aria", power.Teller.for_whom("Aria", power.LOW))
        self.assertEqual(power.Teller.for_whom("Argus", power.LOW), power.LOW)
        self.assertEqual(sum(w == power.BACK for _, w in tries), len(power.NOOBS))

    def test_the_real_command(self):
        import forge_talk
        self.assertEqual(set(power.NOOBS), {n.name for n in forge_talk.NOOBS.values()})
        with mock.patch.object(power.subprocess, "Popen") as started:
            power.Teller.forge_say("Iris", "words")
        self.assertEqual(started.call_args.args[0][1:], [str(power.FORGE_SAY), "--from", "Nexus", "Iris", "words"])
        self.assertTrue(power.FORGE_SAY.is_file())


if __name__ == "__main__":
    unittest.main()
