from contextlib import closing
from pathlib import Path
import sys
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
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


if __name__ == "__main__":
    unittest.main()
