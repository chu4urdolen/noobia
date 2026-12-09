#!/usr/bin/env python3
"""Unit tests for common/autonomy/tools/net_doctor.py."""

import unittest

import net_doctor


class NetDoctorTest(unittest.TestCase):
    def test_parse_iw_link_and_station(self):
        link_txt = (
            "Connected to aa:bb:cc:dd:ee:ff (on wlan0)\n"
            "\tSSID: NoobiaLAN\n"
            "\tfreq: 5180\n"
            "\tsignal: -54 dBm\n"
            "\trx bitrate: 433.3 MBit/s VHT-MCS 9 80MHz\n"
            "\ttx bitrate: 390.0 MBit/s VHT-MCS 8 80MHz\n"
        )
        link = net_doctor.parse_iw_link(link_txt)
        self.assertTrue(link["connected"])
        self.assertEqual(link["ssid"], "NoobiaLAN")
        self.assertEqual(link["freq_mhz"], 5180)
        self.assertEqual(link["signal_dbm"], -54)

        sta_txt = (
            "Station aa:bb:cc:dd:ee:ff (on wlan0)\n"
            "\tinactive time: 120 ms\n"
            "\trx packets: 1200\n"
            "\ttx packets: 1000\n"
            "\ttx retries: 25\n"
            "\ttx failed: 1\n"
            "\tsignal avg: -55 dBm\n"
            "\tbeacon loss: 0\n"
        )
        sta = net_doctor.parse_iw_station(sta_txt)
        self.assertEqual(sta["tx_retry_pct"], 2.5)
        self.assertEqual(sta["signal_avg_dbm"], -55)

    def test_parse_iw_survey_and_mtr(self):
        survey = (
            "Survey data from wlan0\n"
            "\tfrequency: 2412 MHz\n"
            "\tnoise: -95 dBm\n"
            "Survey data from wlan0\n"
            "\tfrequency: 5180 MHz [in use]\n"
            "\tnoise: -91 dBm\n"
            "\tchannel active time: 1000 ms\n"
            "\tchannel busy time: 125 ms\n"
        )
        s = net_doctor.parse_iw_survey_in_use(survey)
        self.assertEqual(s["freq_mhz"], 5180)
        self.assertEqual(s["channel_busy_pct"], 12.5)

        mtr = (
            "Start: 2026-12-09T20:00:00+0000\n"
            "HOST: lynx  Loss%   Snt   Last   Avg  Best  Wrst StDev\n"
            "  1.|-- 192.168.100.106  0.0%     4    2.1   2.4   1.9   3.1   0.4\n"
        )
        hops = net_doctor.parse_mtr_report(mtr)
        self.assertEqual(len(hops), 1)
        self.assertEqual(hops[0]["host"], "192.168.100.106")
        self.assertEqual(hops[0]["avg_ms"], 2.4)

    def test_parse_ip_neigh_and_validation(self):
        neigh = (
            "192.168.100.106 dev wlan0 lladdr 11:22:33:44:55:66 REACHABLE\n"
            "192.168.100.99 dev wlan0 FAILED\n"
        )
        parsed = net_doctor.parse_ip_neigh(neigh)
        self.assertEqual(len(parsed), 1)
        self.assertEqual(parsed[0]["ip"], "192.168.100.106")

        with self.assertRaises(ValueError):
            net_doctor._valid_iface("wlan0;rm -rf /")
        with self.assertRaises(ValueError):
            net_doctor._valid_host("127.0.0.1 && id", "127.0.0.1")

    def test_unknown_action_returns_error(self):
        res = net_doctor.dispatch({"action": "bogus"})
        self.assertFalse(res["ok"])


if __name__ == "__main__":
    unittest.main()
