#!/usr/bin/env python3
"""Unit tests for lynx/tools/radio/lynx_spectrum_service.py."""

from __future__ import annotations

import unittest

from lynx.tools.radio import lynx_spectrum_service as spec


SAMPLE_RICH_SCAN = """BSS 90:91:64:21:0f:3d(on wlan0) -- associated
\tfreq: 2412.0
\tcapability: ESS Privacy ShortSlotTime (0x0411)
\tsignal: -51.00 dBm
\tSSID: Noobia
\tHT operation:
\t\t * STA channel width: 20 MHz
\tRSN:\t * Version: 1
\t\t * Authentication suites: PSK
\tBSS Load:
\t\t * station count: 4
\t\t * channel utilisation: 33/255
BSS aa:bb:cc:dd:ee:01(on wlan0)
\tfreq: 5180.0
\tcapability: ESS Privacy (0x0411)
\tsignal: -62.00 dBm
\tSSID: Singularity_5G
\tVHT operation:
\t\t * channel width: 1 (80 MHz)
\tRSN:\t * Version: 1
\t\t * Authentication suites: SAE
\tBSS Load:
\t\t * station count: 2
\t\t * channel utilisation: 20/255
"""


class TestLynxSpectrumService(unittest.TestCase):
    def test_rich_parser_fields(self):
        aps = spec.parse_iw_scan(SAMPLE_RICH_SCAN)
        self.assertEqual(len(aps), 2)
        noobia = aps[0]
        self.assertEqual(noobia["ssid"], "Noobia")
        self.assertEqual(noobia["wifi_gen"], "Wi-Fi 4")
        self.assertEqual(noobia["security"], "WPA2-PSK")
        self.assertEqual(noobia["station_count"], 4)
        self.assertAlmostEqual(noobia["channel_util_pct"], 12.9, places=1)

        s5 = aps[1]
        self.assertEqual(s5["band"], "5GHz")
        self.assertEqual(s5["width_mhz"], 80)
        self.assertEqual(s5["wifi_gen"], "Wi-Fi 5")
        self.assertEqual(s5["security"], "WPA3-SAE")

    def test_lynx_four_triggers(self):
        t = spec.SpectrumTracker(cooldown_s=60.0, beacon_jump_dbm=10)
        aps1 = spec.parse_iw_scan(SAMPLE_RICH_SCAN)
        s1 = spec.summarize_spectrum(aps1)
        # Baseline scan is silent
        self.assertEqual(t.evaluate(aps1, s1, 100.0), [])
        # Identical scan is silent
        self.assertEqual(t.evaluate(aps1, s1, 200.0), [])

        # 1. New SSID + unknown BSSID
        aps2 = spec.parse_iw_scan(
            SAMPLE_RICH_SCAN + "BSS 11:22:33:44:55:66(on wlan0)\n\tfreq: 2437\n\tsignal: -55 dBm\n\tSSID: RogueDrone\n"
        )
        evs = t.evaluate(aps2, spec.summarize_spectrum(aps2), 210.0)
        self.assertEqual(len(evs), 1)
        self.assertIn("new SSID: RogueDrone", evs[0][2])
        self.assertIn("unknown BSSID: RogueDrone", evs[0][2])

        # 2. Beacon jumps > 10 dBm after cooldown
        aps3 = [dict(a) for a in aps2]
        aps3[0]["rssi_dbm"] = -38  # Noobia jumped +13 dBm from -51
        evs2 = t.evaluate(aps3, spec.summarize_spectrum(aps3), 300.0)
        self.assertEqual(len(evs2), 1)
        self.assertIn("beacon jump:", evs2[0][2])

        # 3. Gone SSID requires 2 missing scans to confirm
        evs3 = t.evaluate(aps1, s1, 400.0)  # 1st missing scan for RogueDrone -> not yet gone
        # Note: Noobia jumped back from -38 to -51 (-13 dBm) so reset Noobia to -38 for pure gone test
        aps1_same_rssi = [dict(a) for a in aps1]
        aps1_same_rssi[0]["rssi_dbm"] = -38
        t2 = spec.SpectrumTracker(cooldown_s=10.0, beacon_jump_dbm=10)
        t2.evaluate(aps2, spec.summarize_spectrum(aps2), 100.0)
        self.assertEqual(t2.evaluate(aps1, s1, 120.0), [])  # 1st miss -> silent
        evs_gone = t2.evaluate(aps1, s1, 150.0)  # 2nd miss -> confirmed gone!
        self.assertEqual(len(evs_gone), 1)
        self.assertIn("gone SSID: RogueDrone", evs_gone[0][2])

        # 4. 5 GHz suddenly gets crowded
        extra_5g = "".join(
            f"BSS 22:33:44:55:66:0{i}(on wlan0)\n\tfreq: 5180\n\tsignal: -65 dBm\n\tSSID: FiveG_{i}\n"
            for i in range(1, 6)
        )
        aps_5g = spec.parse_iw_scan(SAMPLE_RICH_SCAN + extra_5g)
        evs_5g = t.evaluate(aps_5g, spec.summarize_spectrum(aps_5g), 500.0)
        self.assertEqual(len(evs_5g), 1)
        self.assertIn("5 GHz crowded", evs_5g[0][2])


if __name__ == "__main__":
    unittest.main()
