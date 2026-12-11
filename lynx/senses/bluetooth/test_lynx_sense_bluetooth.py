#!/usr/bin/env python3
"""Unit tests for lynx_sense_bluetooth quiet D-Bus backoff and discovery."""

from __future__ import annotations

from pathlib import Path
import sys
import tempfile
import unittest
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))
import lynx_sense_bluetooth as bt  # noqa: E402


class BluetoothSenseTest(unittest.TestCase):
    def test_missing_dbus_socket_returns_ok_unavailable_without_error_spam(self):
        with tempfile.TemporaryDirectory() as tmp:
            missing = Path(tmp) / "no_such_dbus_sock"
            with mock.patch.object(bt, "DBUS_SOCK", missing):
                res, code = bt.run(dry_run=True, state_file=str(Path(tmp) / "bt.json"))
            self.assertEqual(code, 0)
            self.assertTrue(res["ok"])
            self.assertFalse(res["available"])
            self.assertEqual(res["emitted"], [])
            self.assertIn("D-Bus", res["detail"])

    def test_detect_emits_only_for_new_devices_after_baseline(self):
        obs1 = {"devices": {"AA:BB:CC:DD:EE:01": {"Name": "Watch", "RSSI": -60}}, "powered": True}
        ev1, st1 = bt.detect({}, obs1, 1000.0)
        self.assertEqual(ev1, [])
        obs2 = {"devices": {
            "AA:BB:CC:DD:EE:01": {"Name": "Watch", "RSSI": -60},
            "AA:BB:CC:DD:EE:02": {"Name": "Headset", "RSSI": -55, "Connected": True},
        }, "powered": True}
        ev2, _ = bt.detect(st1, obs2, 1030.0)
        self.assertEqual(len(ev2), 1)
        self.assertIn("Headset", ev2[0].text)


if __name__ == "__main__":
    unittest.main()
