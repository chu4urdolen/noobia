import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lynx_key_sense as ks  # noqa: E402

PROC = """I: Bus=0019 Vendor=0000 Product=0000 Version=0000
N: Name="touchpanel"
H: Handlers=event0

I: Bus=0019 Vendor=0001 Product=0001 Version=0001
N: Name="mtk-kpd"
H: Handlers=kbd event2
"""


class Clock:
    t = 100.0

    def __call__(self):
        return self.t


class KeySenseTest(unittest.TestCase):
    def setUp(self):
        self.lines, self.clock = [], Clock()
        self.p = ks.Presses(lambda e, f, t: self.lines.append((e, dict(f), t)), self.clock)

    def press(self, ms):
        self.p.key(1)
        self.clock.t += ms / 1000
        self.p.key(0)
        self.clock.t += 0.2

    def test_find_device(self):
        with tempfile.NamedTemporaryFile("w") as f:
            f.write(PROC)
            f.flush()
            self.assertEqual(ks.find_device(f.name), "/dev/input/event2")
        self.assertIsNone(ks.find_device("/nonexistent"))

    def test_press_and_hold(self):
        self.press(150)
        self.press(2000)
        self.assertEqual(self.lines[0], ("key.press", {"key": "volume_down", "hold_ms": 150},
                                         "Someone pressed your Volume Down key."))
        self.assertEqual(self.lines[1][0], "key.hold")
        self.assertIn("2.0 s", self.lines[1][2])

    def test_release_without_press_and_repeat_ignored(self):
        self.p.key(0)
        self.p.key(1)
        self.p.key(2)          # autorepeat
        self.clock.t += 0.1
        self.p.key(0)
        self.assertEqual(len(self.lines), 1)

    def test_bounded_per_minute_and_counted(self):
        for _ in range(ks.MAX_PER_MIN + 5):
            self.press(50)
        self.assertEqual(len(self.lines), ks.MAX_PER_MIN)
        self.clock.t += 60
        self.press(50)
        self.assertEqual(self.lines[-1][1]["missed"], 5)

    def test_read_events_from_a_file(self):
        with tempfile.NamedTemporaryFile() as f:
            for v in (1, 0):
                f.write(ks.EVENT.pack(0, 0, ks.EV_KEY, ks.KEY_VOLUMEDOWN, v))
                f.write(ks.EVENT.pack(0, 0, 0, 0, 0))            # EV_SYN
            f.write(ks.EVENT.pack(0, 0, ks.EV_KEY, 115, 1))      # volume up: not ours
            f.flush()
            ks.DISABLE = Path("/nonexistent/disable")
            ks.read_events(f.name, self.p)
        self.assertEqual([l[0] for l in self.lines], ["key.press"])


if __name__ == "__main__":
    unittest.main()
