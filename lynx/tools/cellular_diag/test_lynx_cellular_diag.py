"""Unit tests for Lynx autonomous cellular & 5G diagnostic toolkit."""

from __future__ import annotations

import json
import tempfile
import time
import unittest
from pathlib import Path
from unittest.mock import patch
from lynx.tools.cellular_diag import lynx_cellular_diag as cell

cell_mod = cell


class TestCellularDiag(unittest.TestCase):
    def test_5g_bands_Nord3(self):
        res = cell.bands_5g()
        self.assertTrue(res["ok"])
        self.assertEqual(res["nr_bands_count"], 13)
        self.assertIn("n78", res["nr_bands"])
        self.assertIn("n1", res["nr_bands"])
        self.assertEqual(res["lte_bands_count"], 21)
        self.assertIn("5G radio capability audit", res["sentence"])

    def _world(self, td, boot="md1:4 | md2:n/a", address=True, cell=None, feeder=None):
        td = Path(td)
        (td / "boot").write_text(boot)
        for name, data in (("cell", cell), ("feeder", feeder)):
            if data:
                (td / name).write_text(json.dumps({"t": time.time(), **data}))
        out = "14: ccmni0 inet 10.0.0.1/32 scope global" if address else ""
        return patch.multiple(cell_mod, BOOT_FILE=td / "boot", CELL_FILE=td / "cell", FEEDER_FILE=td / "feeder",
                              run_cmd=lambda *a, **k: (0, out, ""))

    def test_running_modem_is_never_called_standby(self):
        with tempfile.TemporaryDirectory() as td, self._world(td):
            for res in (cell.cell_recon(), cell.sim_check()):
                self.assertIn("modem is running", res["sentence"])
                self.assertIn("no fresh reading", res["sentence"])
                self.assertNotIn("standby", res["sentence"])
            self.assertIsNone(cell.cell_recon()["active"])
            self.assertTrue(cell.sim_check()["card_present"])

    def test_real_readings_are_told(self):
        data = {"registration": "registered", "operator": "Vivacom", "rat": "LTE", "serving": {"rsrp": -95}}
        with tempfile.TemporaryDirectory() as td, self._world(td, cell=data):
            res = cell.cell_recon()
            self.assertTrue(res["active"])
            self.assertIn("registered on Vivacom, LTE, signal -95 dBm", res["sentence"])

    def test_modem_off_and_stale_reading(self):
        with tempfile.TemporaryDirectory() as td, self._world(td, boot="md1:0", address=False, cell={"t": 1}):
            res = cell.sim_check()
            self.assertIn("modem is off", res["sentence"])
            self.assertIsNone(res["card_present"])

    def test_at_probe_reports_the_stuck_channel(self):
        with tempfile.TemporaryDirectory() as td, self._world(td, feeder={"state": "stuck", "detail": "no reply"}), \
                patch("os.path.exists", return_value=True):
            self.assertIn("stuck (no reply)", cell.at_probe()["sentence"])

    @patch("lynx.tools.cellular_diag.lynx_cellular_diag.glob.glob")
    @patch("lynx.tools.cellular_diag.lynx_cellular_diag.run_cmd")
    def test_modem_status(self, mock_cmd, mock_glob):
        mock_glob.return_value = ["/dev/ccci_ioctl0", "/dev/ttyC0", "/dev/ccci_md1_sta"]
        mock_cmd.return_value = (0, "ccci_md_all 561152 4\nccmni 40960 1", "")
        with patch.object(Path, "read_text", return_value="md1:0"):
            with patch("os.path.exists", return_value=True):
                res = cell.modem_status()
                self.assertTrue(res["ok"])
                self.assertEqual(res["ccci_nodes_count"], 3)
                self.assertIn("Cellular modem status", res["sentence"])

    def test_action_lock_concurrency(self):
        with tempfile.TemporaryDirectory() as tmpdir:
            with patch("lynx.tools.cellular_diag.lynx_cellular_diag.LOCK_DIR", Path(tmpdir)):
                lock1 = cell.ActionLock("test_cell")
                lock2 = cell.ActionLock("test_cell")
                self.assertTrue(lock1.acquire())
                self.assertFalse(lock2.acquire())
                lock1.release()
                self.assertTrue(lock2.acquire())
                lock2.release()


if __name__ == "__main__":
    unittest.main()
