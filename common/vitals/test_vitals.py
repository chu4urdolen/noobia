"""Tests for the universal machine vitals snapshot (runs on this machine, read-only)."""

import json
import subprocess
import sys
import unittest
from pathlib import Path
from unittest.mock import patch

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import vitals  # noqa: E402


class Snapshot(unittest.TestCase):
    def test_cli_prints_one_json_snapshot(self):
        out = subprocess.run([sys.executable, str(HERE / "vitals.py"), "--sample", "0.1"],
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        d = json.loads(out.stdout)
        for key in ("hostname", "cpu_pct", "memory", "temps", "disks", "net", "top", "services", "ports"):
            self.assertIn(key, d)
        self.assertGreater(d["memory"]["total_gib"], 0)

    def test_runs_from_stdin_like_over_ssh(self):
        out = subprocess.run([sys.executable, "-", "--sample", "0.1"], input=(HERE / "vitals.py").read_text(),
                             capture_output=True, text=True, timeout=30)
        self.assertEqual(out.returncode, 0, out.stderr)
        self.assertIn("cpu_pct", json.loads(out.stdout))

    def test_fuel_gauge_battery_like_lynx(self):
        snapshot = ("capacity_percent=87\ngauge_current_ma_signed=-212\npack_voltage_mv=8400\n"
                    "temperature_millidegrees_celsius=32700\n")
        listing = {"/sys/class/power_supply": [], "/sys/bus/i2c/devices": ["7-0055"]}
        with patch.object(vitals.os.path, "isdir", lambda p: p in listing), \
             patch.object(vitals.os, "listdir", lambda p: listing[p]), \
             patch.object(vitals, "_read", lambda p, d="": snapshot if p.endswith("battery_snapshot") else d):
            b = vitals.battery()
        self.assertEqual((b["capacity"], b["status"], b["voltage_v"], b["temp"]), (87.0, "Discharging", 8.4, 32.7))

    def test_peripheral_battery_is_not_the_machines(self):
        files = {"/sys/class/power_supply/mouse/type": "Battery\n", "/sys/class/power_supply/mouse/scope": "Device\n",
                 "/sys/class/power_supply/mouse/capacity": "50\n"}
        listing = {"/sys/class/power_supply": ["mouse"]}
        with patch.object(vitals.os.path, "isdir", lambda p: p in listing), \
             patch.object(vitals.os, "listdir", lambda p: listing[p]), \
             patch.object(vitals, "_read", lambda p, d="": files.get(p, d)):
            self.assertIsNone(vitals.battery())


if __name__ == "__main__":
    unittest.main()
