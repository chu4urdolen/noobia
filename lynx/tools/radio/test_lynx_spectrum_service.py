#!/usr/bin/env python3
"""Unit tests for lynx/tools/radio/lynx_spectrum_service.py."""

from __future__ import annotations

import unittest

from lynx.tools.radio import lynx_spectrum_service as spec


SAMPLE_PROC_WIRELESS = """Inter-| sta-|   Quality        |   Discarded packets               | Missed | WE
 face | tus | link level noise |  nwid  crypt   frag  retry   misc | beacon | 22
 wlan0: 0000    0.  207.    0.       0      0      0      0      0        0
 wlan1: 0000    0     0     0        0      0      0      0      0        0
"""

SAMPLE_IW_LINK = """Connected to 90:91:64:21:0f:3d (on wlan0)
\tSSID: Noobia
\tfreq: 2412.0
\tRX: 16561498 bytes (35320 packets)
\tsignal: -49 dBm
"""

SAMPLE_IW_SCAN = """BSS 90:91:64:21:0f:3d(on wlan0) -- associated
\tfreq: 2412
\tsignal: -49.00 dBm
\tSSID: Noobia
BSS aa:bb:cc:dd:ee:01(on wlan0)
\tfreq: 5180
\tsignal: -62.00 dBm
\tSSID: Singularity_5G
BSS aa:bb:cc:dd:ee:02(on wlan0)
\tfreq: 2412
\tsignal: -84.00 dBm
\tSSID: FarNeighbor
"""


class TestLynxSpectrumService(unittest.TestCase):
    def test_parsers(self):
        self.assertEqual(spec.parse_proc_net_wireless(SAMPLE_PROC_WIRELESS), -49)
        link = spec.parse_iw_link(SAMPLE_IW_LINK)
        self.assertTrue(link["connected"])
        self.assertEqual(link["rssi_dbm"], -49)
        self.assertEqual(link["channel"], 1)
        self.assertEqual(link["band"], "2.4GHz")

        aps = spec.parse_iw_scan(SAMPLE_IW_SCAN)
        self.assertEqual(len(aps), 3)
        self.assertEqual(aps[0]["ssid"], "Noobia")
        summary = spec.summarize_spectrum(aps)
        self.assertEqual(summary["ap_count"], 3)
        self.assertEqual(summary["bands"], {"2.4GHz": 2, "5GHz": 1})
        self.assertEqual(summary["dominant_channel"], "2.4GHz:ch1")
        # Only -49 and -62 are >= -75 dBm
        self.assertEqual(len(summary["strong_bssids"]), 2)

    def test_rssi_hysteresis_and_cooldown(self):
        t = spec.RadioTracker(rssi_delta_dbm=6, rssi_cooldown_s=15.0)
        bt = {"present": False, "adapters": [], "devices": []}
        cell = {"operstate": "down"}

        # First sample establishes baseline -> no emit
        self.assertEqual(t.check_rssi({"iface": "wlan0", "connected": True, "rssi_dbm": -50, "freq_mhz": 2412}, bt, cell, 100.0), [])
        # Small 3 dBm jitter -> suppressed
        self.assertEqual(t.check_rssi({"iface": "wlan0", "connected": True, "rssi_dbm": -53, "freq_mhz": 2412}, bt, cell, 101.0), [])
        # 8 dBm drop after cooldown -> emits
        evs = t.check_rssi({"iface": "wlan0", "connected": True, "rssi_dbm": -58, "freq_mhz": 2412}, bt, cell, 120.0)
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0][0], "rssi.change")
        self.assertIn("-58 dBm", evs[0][2])
        # Another 8 dBm drop inside 15 s cooldown -> suppressed
        self.assertEqual(t.check_rssi({"iface": "wlan0", "connected": True, "rssi_dbm": -66, "freq_mhz": 2412}, bt, cell, 125.0), [])

    def test_spectrum_diff_emits_on_new_strong_ap(self):
        t = spec.RadioTracker(spectrum_cooldown_s=30.0)
        s1 = spec.summarize_spectrum(spec.parse_iw_scan(SAMPLE_IW_SCAN))
        self.assertEqual(t.check_spectrum(s1, 100.0), [])
        # Same scan -> no emit
        self.assertEqual(t.check_spectrum(s1, 140.0), [])
        # New strong AP appears after cooldown -> emits
        s2 = spec.summarize_spectrum(spec.parse_iw_scan(
            SAMPLE_IW_SCAN + "BSS 11:22:33:44:55:66(on wlan0)\n\tfreq: 5220\n\tsignal: -55.00 dBm\n\tSSID: RogueDrone\n"
        ))
        evs = t.check_spectrum(s2, 145.0)
        self.assertEqual(len(evs), 1)
        self.assertEqual(evs[0][0], "channel.change")
        self.assertIn("RogueDrone", evs[0][2])


if __name__ == "__main__":
    unittest.main()
