#!/usr/bin/env python3
"""Unit tests for common/autonomy/tools/lynx_diagnostics.py."""

import os
from pathlib import Path
import tempfile
import unittest

import lynx_diagnostics


class LynxDiagnosticsTest(unittest.TestCase):
    def test_render_bar_chart_ppm_dimensions_and_header(self):
        rows = [
            ("NEXUS", 3.0, 25.0, "3.0MS", (76, 175, 109)),
            ("ARGUS", 4.8, 25.0, "4.8MS", (76, 175, 109)),
            ("ROUTER", 5.5, 25.0, "5.5MS", (74, 144, 217)),
        ]
        ppm = lynx_diagnostics.render_bar_chart_ppm("NOOBIA FLEET", "LAN RTT", rows)
        hdr = b"P6\n200 200\n255\n"
        self.assertTrue(ppm.startswith(hdr))
        self.assertEqual(len(ppm), len(hdr) + 200 * 200 * 3)

    def test_publish_graph_writes_ppm_and_meta(self):
        with tempfile.TemporaryDirectory() as td:
            old = os.environ.get("NOOBIA_DIAG_DISPLAY_DIR")
            os.environ["NOOBIA_DIAG_DISPLAY_DIR"] = td
            try:
                ok = lynx_diagnostics.publish_graph(
                    "BODY DOCTOR", "UFS WEAR 0X01",
                    [("BATTERY", 99.0, 100.0, "99%", (76, 175, 109))],
                )
                self.assertTrue(ok)
                self.assertTrue((Path(td) / "diag_graph.ppm").is_file())
                self.assertTrue((Path(td) / "diag_graph.txt").is_file())
                meta = (Path(td) / "diag_graph.meta").read_text().splitlines()
                self.assertEqual(meta[1], "BODY DOCTOR")
            finally:
                if old is None:
                    os.environ.pop("NOOBIA_DIAG_DISPLAY_DIR", None)
                else:
                    os.environ["NOOBIA_DIAG_DISPLAY_DIR"] = old

    def test_peripherals_and_unknown_action(self):
        res = lynx_diagnostics.dispatch({"action": "peripherals", "show_graph": False})
        self.assertTrue(res["ok"])
        self.assertEqual(res["action"], "peripherals")
        self.assertFalse(lynx_diagnostics.dispatch({"action": "bogus"})["ok"])

    def test_rose_net_intel_parsers_and_baseline(self):
        import _rose_net_intel as rni
        dev_txt = (
            "Inter-|   Receive | Transmit\n"
            " face |bytes packets errs drop fifo frame compressed multicast|bytes packets errs drop fifo colls carrier compressed\n"
            "    lo: 100 1 0 0 0 0 0 0 100 1 0 0 0 0 0 0\n"
            " wlan0: 2048 10 1 2 0 0 0 0 4096 20 0 3 0 0 0 0\n"
        )
        devs = rni.parse_proc_net_dev(dev_txt)
        self.assertNotIn("lo", devs)
        self.assertEqual(devs["wlan0"]["rx_bytes"], 2048)
        self.assertEqual(devs["wlan0"]["tx_drop"], 3)

        snmp_txt = (
            "Tcp: RtoAlgorithm RtoMin RtoMax MaxConn ActiveOpens PassiveOpens AttemptFails EstabResets CurrEstab InSegs OutSegs RetransSegs InErrs OutRsts\n"
            "Tcp: 1 200 120000 -1 50 10 2 1 5 1000 500 5 0 1\n"
        )
        tcp = rni.parse_proc_net_snmp_tcp(snmp_txt)
        self.assertEqual(tcp["RetransSegs"], 5)
        self.assertEqual(tcp["AttemptFails"], 2)

        base = {"ssid": "Noobia", "bssid": "aa:bb:cc:dd:ee:01", "gateway_ip": "192.168.100.1",
                "gateway_mac": "11:22:33:44:55:66", "dns_servers": ["192.168.100.1"]}
        changed = dict(base, gateway_mac="ff:ee:dd:cc:bb:aa", dns_servers=["8.8.8.8"])
        alerts = rni.compare_security_baseline(changed, base)
        self.assertEqual(len(alerts), 2)
        self.assertTrue(any("gateway_mac_changed" in a for a in alerts))
        self.assertTrue(any("dns_changed" in a for a in alerts))


if __name__ == "__main__":
    unittest.main()
