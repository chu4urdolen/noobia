import json
import os
from pathlib import Path
import sys
from types import SimpleNamespace
import unittest

NOOBIA = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(NOOBIA))
from common.autonomy.senses import air, gnss  # noqa: E402


def walk(sense, observations):
    state, said = {}, []
    for obs in observations:
        found, state = sense.detect(state, obs, 1000.0)
        said += [e.event for e in found]
    return said, state


class Gnss(unittest.TestCase):
    def test_position_never_leaves_the_reader(self):
        rows = [{"class": "TPV", "mode": 3, "lat": 42.123, "lon": 23.456}, {"class": "SKY", "satellites": [{"used": True}, {"used": False}]}]
        out = gnss.summarise(map(json.dumps, rows))
        self.assertEqual(out, {"fix": True, "seen": 2, "used": 1})

    def test_no_receiver_is_an_error_not_a_lost_fix(self):
        with self.assertRaises(RuntimeError):
            gnss.summarise([json.dumps({"class": "VERSION"})])

    def test_only_steady_changes_are_told(self):
        yes, no = {"fix": True}, {"fix": False}
        self.assertEqual(walk(gnss.GnssSense(), [no] * 5)[0], [])
        self.assertEqual(walk(gnss.GnssSense(), [no] * 3 + [yes, no] * 4)[0], [])
        self.assertEqual(walk(gnss.GnssSense(), [no] * 3 + [yes] * 5 + [no] * 5)[0], ["fix.gained", "fix.lost"])


class AirTests(unittest.TestCase):
    TEXT = "    AdvA:  aa:bb:cc:dd:ee:01 (random)\n    AdvA:  AA:BB:CC:DD:EE:01 (random)\n    ScanA: aa:bb:cc:dd:ee:09\n    AdvA:  aa:bb:cc:dd:ee:02 (public)\n"

    def test_counts_different_advertisers(self):
        run = lambda *a, **k: SimpleNamespace(returncode=124, stdout=self.TEXT)  # noqa: E731
        self.assertEqual(air.ubertooth_count(run=run), 2)

    def test_a_missing_ubertooth_is_an_error_not_silence(self):
        with self.assertRaises(RuntimeError):
            air.ubertooth_count(run=lambda *a, **k: SimpleNamespace(returncode=1, stdout=""))

    def test_wifi_never_asks_for_names_or_addresses(self):
        asked = []
        run = lambda argv, **k: asked.append(argv) or SimpleNamespace(returncode=0, stdout="2412 MHz\n5180 MHz\n")  # noqa: E731
        self.assertEqual(air.wifi_count("x", run=run, find=lambda i: "wlan9"), 2)
        self.assertEqual(asked[0][asked[0].index("-f") + 1], "FREQ")

    def test_a_hung_wifi_adapter_is_an_error_not_silence(self):
        with self.assertRaises(RuntimeError):
            air.wifi_count("x", run=lambda *a, **k: SimpleNamespace(returncode=0, stdout=""), find=lambda i: "wlan9")

    def test_level_changes_once_and_only_a_number_is_kept(self):
        said, state = walk(air.ble_air(lambda: 0), [{"count": n} for n in (3, 6, 7, 20, 26, 40, 24, 10)])
        self.assertEqual(said, ["level.lively", "level.crowded", "level.lively"])
        self.assertEqual(state, {"level": "lively", "count": 10})


if __name__ == "__main__":
    unittest.main()
