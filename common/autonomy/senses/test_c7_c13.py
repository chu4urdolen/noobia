#!/usr/bin/env python3
"""Unit tests for PLACEMENT.md C7-C13 generic Linux pieces (Gwyn's half of #1844)."""
from __future__ import annotations

from pathlib import Path
import tempfile
import unittest

from common.autonomy.senses.thermal import ThermalSense, read_zones
from common.autonomy.senses.wifi import WifiSense, read_carrier


class ThermalTest(unittest.TestCase):
    def test_zones_read_and_named(self):
        with tempfile.TemporaryDirectory() as d:
            for i, (kind, mc) in enumerate([("cpu-thermal", "51234"), ("cpu-thermal", "40000"), ("bad", "x")]):
                z = Path(d, f"thermal_zone{i}"); z.mkdir()
                (z / "temp").write_text(mc + "\n"); (z / "type").write_text(kind + "\n")
            self.assertEqual(read_zones(str(Path(d, "thermal_zone*"))), {"cpu-thermal": 51234, "cpu-thermal#2": 40000})

    def test_one_event_per_hot_episode(self):
        t = [30000]
        s = ThermalSense(read_fn=lambda: {"soc": t[0]})
        ev, st = s.detect({}, s.observe(), 0)
        self.assertEqual(ev, [])
        for mc, want in [(43000, ["hot"]), (45000, []), (40000, []), (37000, ["cooled"]), (42000, ["hot"])]:
            t[0] = mc
            ev, st = s.detect(st, s.observe(), 0)
            self.assertEqual([e.event for e in ev], want, mc)

    def test_hot_at_boot_is_baseline_and_no_zones_is_silent(self):
        s = ThermalSense(read_fn=lambda: {"soc": 60000})
        ev, st = s.detect({}, s.observe(), 0)
        self.assertEqual((ev, st["hot"]), ([], True))
        quiet = ThermalSense(read_fn=dict)
        self.assertEqual(quiet.detect(st, quiet.observe(), 0), ([], st))
        with self.assertRaises(ValueError):
            ThermalSense(hot_mc=40000, rearm_mc=40000)


class WifiTest(unittest.TestCase):
    def test_carrier_reading(self):
        with tempfile.TemporaryDirectory() as d:
            Path(d, "wlan0").mkdir(); Path(d, "wlan0", "carrier").write_text("1\n")
            Path(d, "eth9").mkdir()
            self.assertTrue(read_carrier("wlan0", d))
            self.assertFalse(read_carrier("eth9", d))       # exists, link down
            self.assertIsNone(read_carrier("nope", d))      # no such interface

    def test_link_and_weak_signal(self):
        c, sig = [True], [-60]
        s = WifiSense(carrier_fn=lambda i: c[0], link_fn=lambda i: {"signal_dbm": sig[0], "ssid": "MTEL-4064"})
        ev, st = s.detect({}, s.observe(), 0)
        self.assertEqual(ev, [])
        steps = [(True, -78, ["rssi.low"]), (True, -80, []), (True, -72, []), (True, -69, []),
                 (True, -76, ["rssi.low"]), (False, None, ["link.down"]), (True, -60, ["link.up"])]
        for carrier, dbm, want in steps:
            c[0], sig[0] = carrier, dbm
            ev, st = s.detect(st, s.observe(), 0)
            self.assertEqual([e.event for e in ev], want, (carrier, dbm))
        self.assertEqual(ev[0].fields, {"iface": "wlan0", "ssid": "MTEL-4064"})

    def test_missing_interface_is_silent(self):
        s = WifiSense(iface="wlan7", carrier_fn=lambda i: None)
        self.assertEqual(s.detect({}, s.observe(), 0), ([], {}))


if __name__ == "__main__":
    unittest.main()
