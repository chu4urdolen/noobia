"""lynx_bluetoothd: the factory address with nvdata already mounted, and the health rules."""
import json
from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lynx_bluetoothd as bt  # noqa: E402

ADDRESS = bytes.fromhex("020304050607")


def status(*issues, capacity=80):
    return {"issues": list(issues), "battery": {"capacity_percent": capacity}}


class AddressTest(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.runtime = self.root / "run"
        self.runtime.mkdir()
        self.mounts = self.root / "mounts"
        for name, value in (("RUNTIME", self.runtime), ("MOUNTS", self.mounts)):
            p = mock.patch.object(bt, name, value)
            p.start()
            self.addCleanup(p.stop)

    def put_address(self, base, data=ADDRESS):
        (base / "APCFG/APRDEB").mkdir(parents=True)
        (base / "APCFG/APRDEB/BT_Addr").write_bytes(data + b"rest")

    def test_reads_through_the_modem_stacks_mount(self):
        vendor = self.root / "vendor-nvdata"
        self.put_address(vendor)
        self.mounts.write_text(f"/dev/sdc1 / ext4 rw 0 0\n/dev/sdc10 {vendor} ext4 rw,norecovery 0 0\n")
        with mock.patch.object(bt, "run") as run:
            self.assertEqual(bt.factory_address_file().read_bytes(), ADDRESS)
        run.assert_not_called()             # neither mount nor umount
        self.assertTrue(vendor.is_dir())    # and their mountpoint stays

    def test_mounts_read_only_when_nobody_has_it(self):
        self.mounts.write_text("/dev/sdc1 / ext4 rw 0 0\n/dev/sdc100 /x ext4 rw 0 0\n")
        calls = []

        def run(command, timeout=10):
            calls.append(command)
            if command[0] == "mount":
                self.put_address(Path(command[-1]))
            else:
                import shutil
                shutil.rmtree(Path(command[-1]) / "APCFG")
        with mock.patch.object(bt, "run", run):
            self.assertEqual(bt.factory_address_file().read_bytes(), ADDRESS)
        self.assertEqual([c[0] for c in calls], ["mount", "umount"])
        self.assertIn("ro,noload", calls[0][4])
        self.assertFalse((self.runtime / "nvdata").exists())

    def test_refuses_an_empty_address(self):
        vendor = self.root / "v"
        self.put_address(vendor, b"\0" * 6)
        self.mounts.write_text(f"/dev/sdc10 {vendor} ext4 rw 0 0\n")
        with self.assertRaises(RuntimeError):
            bt.factory_address_file()


class HealthTest(unittest.TestCase):
    def test_rules(self):
        p = bt.health_problems
        self.assertEqual(p(status(), False), [])
        self.assertEqual(p(status("wifi_unavailable"), False), [])
        self.assertEqual(p(status("thermal_hot", "battery_warm"), False), ["battery_warm", "thermal_hot"])
        self.assertEqual(p(status("thermal_hot", "battery_warm", "battery_at_reserve", capacity=10), True), [])
        self.assertEqual(p(status("thermal_unavailable"), True), ["thermal_unavailable"])
        self.assertEqual(p(status(capacity=14), False), ["battery_low"])

    def test_reads_the_issues_and_never_raises(self):
        with mock.patch.object(bt, "run", return_value=json.dumps(status("root_space_low"))) as run:
            self.assertEqual(bt.health(), ["root_space_low"])
        self.assertNotIn("--assert-ready", run.call_args[0][0])
        for bad in (RuntimeError("x"), bt.subprocess.TimeoutExpired("lynx-status", 8)):
            with mock.patch.object(bt, "run", side_effect=bad):
                self.assertTrue(bt.health()[0].startswith("status_unreadable_"))
        with mock.patch.object(bt, "run", return_value="not json"):
            self.assertTrue(bt.health()[0].startswith("status_unreadable_"))


if __name__ == "__main__":
    unittest.main()
