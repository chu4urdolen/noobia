#!/usr/bin/env python3
"""Unit tests for lynx/tools/radio/lynx_rssi_service.py."""

from __future__ import annotations

import unittest

from lynx.tools.radio import lynx_rssi_service as rssi_mod


SAMPLE_PROC_WIRELESS = """Inter-| sta-|   Quality        |   Discarded packets               | Missed | WE
 face | tus | link level noise |  nwid  crypt   frag  retry   misc | beacon | 22
 wlan0: 0000    0.  207.    0.       0      0      0      0      0        0
"""

SAMPLE_IW_LINK = """Connected to 90:91:64:21:0f:3d (on wlan0)
\tSSID: Noobia
\tfreq: 2412.0
\tsignal: -49 dBm
"""


class TestLynxRssiService(unittest.TestCase):
    def test_parsers(self):
        self.assertEqual(rssi_mod.parse_proc_net_wireless(SAMPLE_PROC_WIRELESS), -49)
        link = rssi_mod.parse_iw_link(SAMPLE_IW_LINK)
        self.assertTrue(link["connected"])
        self.assertEqual(link["ssid"], "Noobia")
        self.assertEqual(link["rssi_dbm"], -49)
        self.assertEqual(link["channel"], 1)

    def test_noobia_below_minus_55_rule_and_hysteresis(self):
        t = rssi_mod.RssiTracker(delta_dbm=10, cooldown_s=60.0)
        bt = {"present": False, "adapters": [], "devices": []}
        cell = {"operstate": "down"}

        # Baseline at -50 dBm -> no emit
        self.assertEqual(t.check({"iface": "wlan0", "connected": True, "ssid": "Noobia", "rssi_dbm": -50, "freq_mhz": 2412}, bt, cell, 100.0), [])
        # Drops to -56 dBm (< -55) -> emits immediately!
        evs = t.check({"iface": "wlan0", "connected": True, "ssid": "Noobia", "rssi_dbm": -56, "freq_mhz": 2412}, bt, cell, 102.0)
        self.assertEqual(len(evs), 1)
        self.assertIn("below -55 dBm", evs[0][2])
        # Stays at -57 dBm -> does not re-spam
        self.assertEqual(t.check({"iface": "wlan0", "connected": True, "ssid": "Noobia", "rssi_dbm": -57, "freq_mhz": 2412}, bt, cell, 110.0), [])
        # Recovers to -50 dBm (>= -51) -> clears latch silently
        self.assertEqual(t.check({"iface": "wlan0", "connected": True, "ssid": "Noobia", "rssi_dbm": -50, "freq_mhz": 2412}, bt, cell, 120.0), [])
        # Drops again to -58 dBm -> alerts again
        evs2 = t.check({"iface": "wlan0", "connected": True, "ssid": "Noobia", "rssi_dbm": -58, "freq_mhz": 2412}, bt, cell, 125.0)
        self.assertEqual(len(evs2), 1)

    def test_general_10dbm_shift_and_cooldown(self):
        t = rssi_mod.RssiTracker(delta_dbm=10, cooldown_s=60.0)
        bt = {"present": False, "adapters": [], "devices": []}
        cell = {"operstate": "down"}
        self.assertEqual(t.check({"iface": "wlan0", "connected": True, "ssid": "OtherNet", "rssi_dbm": -50, "freq_mhz": 5180}, bt, cell, 100.0), [])
        # 6 dBm jitter ignored
        self.assertEqual(t.check({"iface": "wlan0", "connected": True, "ssid": "OtherNet", "rssi_dbm": -56, "freq_mhz": 5180}, bt, cell, 170.0), [])
        # 12 dBm shift after cooldown -> emits
        evs = t.check({"iface": "wlan0", "connected": True, "ssid": "OtherNet", "rssi_dbm": -62, "freq_mhz": 5180}, bt, cell, 175.0)
        self.assertEqual(len(evs), 1)
        self.assertIn("-62 dBm", evs[0][2])


if __name__ == "__main__":
    unittest.main()
