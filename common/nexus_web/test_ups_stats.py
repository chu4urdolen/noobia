import unittest
import ups_stats


SAMPLE_UPSC = """\
battery.charge: 100
battery.voltage: 2.27
device.mfr: Turbo-X
device.model: EA902PRO-LCD 2000VA/1800W
input.frequency: 49.9
input.voltage: 229.7
output.voltage: 220.1
ups.beeper.status: enabled
ups.firmware: V33
ups.load: 12
ups.mfr: Turbo-X
ups.model: EA902PRO-LCD 2000VA/1800W
ups.power.nominal: 2000
ups.realpower.nominal: 1800
ups.status: OL
ups.temperature: 22.0
ups.type: online
"""


class TestUpsStats(unittest.TestCase):
    def test_parse_upsc_basic(self):
        d = ups_stats.parse_upsc(SAMPLE_UPSC)
        self.assertEqual(d["status"], "OL")
        self.assertTrue(d["online"])
        self.assertFalse(d["on_battery"])
        self.assertAlmostEqual(d["input_v"], 229.7)
        self.assertAlmostEqual(d["output_v"], 220.1)
        self.assertAlmostEqual(d["input_freq"], 49.9)
        self.assertEqual(d["load_pct"], 12.0)
        self.assertEqual(d["est_watts"], 216)
        self.assertEqual(d["bat_pct"], 100.0)
        self.assertAlmostEqual(d["bat_v"], 2.27)
        self.assertEqual(d["power_nominal_va"], 2000)
        self.assertEqual(d["realpower_nominal_w"], 1800)
        self.assertEqual(d["model"], "EA902PRO-LCD 2000VA/1800W")

    def test_sampler_tracks_history_and_events(self):
        readings = [
            ups_stats.parse_upsc(SAMPLE_UPSC),
            ups_stats.parse_upsc(SAMPLE_UPSC.replace("ups.status: OL", "ups.status: OB").replace("input.voltage: 229.7", "input.voltage: 0.0")),
            ups_stats.parse_upsc(SAMPLE_UPSC.replace("input.voltage: 229.7", "input.voltage: 198.5")),
        ]
        idx = {"i": 0}

        def reader():
            r = readings[idx["i"]]
            idx["i"] += 1
            return r

        s = ups_stats.UpsSampler(reader=reader)
        snap1 = s.sample()
        self.assertTrue(snap1["available"])
        self.assertEqual(len(snap1["events"]), 0)

        snap2 = s.sample()
        self.assertTrue(snap2["ups"]["on_battery"])
        self.assertEqual(len(snap2["events"]), 1)
        self.assertIn("OL -> OB", snap2["events"][0]["message"])

        snap3 = s.sample()
        self.assertTrue(snap3["ups"]["online"])
        self.assertEqual(len(snap3["events"]), 3)  # OB -> OL + mains sag
        self.assertEqual(len(snap3["history"]["in_v"]), 3)

    def test_sampler_handles_unavailable(self):
        def broken():
            raise RuntimeError("Data stale")

        s = ups_stats.UpsSampler(reader=broken)
        snap = s.sample()
        self.assertTrue(snap["ready"])
        self.assertFalse(snap["available"])
        self.assertIn("Data stale", snap["error"])


if __name__ == "__main__":
    unittest.main()
