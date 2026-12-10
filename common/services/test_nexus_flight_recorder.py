import json
import os
from pathlib import Path
import socket
import tempfile
import unittest

import nexus_flight_recorder as nfr


class TestNexusFlightRecorder(unittest.TestCase):
    def test_parse_nvidia_smi(self):
        line = "66.16, 400.00, 12, 5, 48, 21000, 41, 2475, 13801, P1, 3, 16, 0x0000000000000000"
        d = nfr.parse_nvidia_smi(line)
        self.assertAlmostEqual(d["power_w"], 66.16)
        self.assertAlmostEqual(d["limit_w"], 400.0)
        self.assertEqual(d["util_pct"], 12)
        self.assertEqual(d["temp_c"], 48)
        self.assertEqual(d["fan_pct"], 41)
        self.assertEqual(d["clk_gr_mhz"], 2475)
        self.assertEqual(d["pstate"], "P1")
        self.assertEqual(d["pcie_gen"], 3)
        self.assertEqual(d["pcie_width"], 16)

    def test_parse_nut_list_var(self):
        raw = (
            'BEGIN LIST VAR nexus-ups\n'
            'VAR nexus-ups battery.charge "100"\n'
            'VAR nexus-ups battery.voltage "2.27"\n'
            'VAR nexus-ups input.frequency "50.0"\n'
            'VAR nexus-ups input.voltage "229.7"\n'
            'VAR nexus-ups output.voltage "220.1"\n'
            'VAR nexus-ups ups.load "34"\n'
            'VAR nexus-ups ups.status "OL"\n'
            'VAR nexus-ups ups.temperature "22.0"\n'
            'END LIST VAR nexus-ups\n'
        )
        d = nfr.parse_nut_list_var(raw)
        self.assertEqual(d["st"], "OL")
        self.assertAlmostEqual(d["in_v"], 229.7)
        self.assertAlmostEqual(d["out_v"], 220.1)
        self.assertEqual(d["load"], 34)
        self.assertEqual(d["bat"], 100)
        self.assertAlmostEqual(d["bat_v"], 2.27)

    def test_parse_aer_total(self):
        self.assertEqual(nfr.parse_aer_total("RxErr 0\nTOTAL_ERR_COR 3\n"), 3)
        self.assertEqual(nfr.parse_aer_total("TOTAL_ERR_FATAL 0\n"), 0)
        self.assertIsNone(nfr.parse_aer_total("nothing here"))

    def test_writer_rotation_and_udp_mirror(self):
        srv = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        srv.bind(("127.0.0.1", 0))
        srv.settimeout(1.0)
        port = srv.getsockname()[1]
        try:
            with tempfile.TemporaryDirectory() as td:
                w = nfr.FlightWriter(Path(td), udp_target=f"127.0.0.1:{port}", max_bytes=120)
                w.write({"seq": 1, "msg": "x" * 80})
                w.write({"seq": 2, "msg": "y" * 80})
                w.write({"seq": 3, "msg": "z" * 80})
                w.close()
                pkt1, _ = srv.recvfrom(4096)
                pkt2, _ = srv.recvfrom(4096)
                self.assertEqual(json.loads(pkt1)["seq"], 1)
                self.assertEqual(json.loads(pkt2)["seq"], 2)
                self.assertTrue((Path(td) / "flight_recorder.jsonl.1").exists())
        finally:
            srv.close()

    def test_incident_bundle_only_on_unclean_tail(self):
        with tempfile.TemporaryDirectory() as td:
            p = Path(td) / "flight_recorder.jsonl"
            p.write_text('{"ev":"SHUTDOWN"}\n', encoding="utf-8")
            self.assertIsNone(nfr.maybe_write_incident_bundle(Path(td)))

            p.write_text('{"t":1,"gpu":{"power_w":540}}\n', encoding="utf-8")
            inc = nfr.maybe_write_incident_bundle(Path(td))
            self.assertIsNotNone(inc)
            self.assertTrue(inc.exists())
            self.assertIn("power_w", inc.read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
