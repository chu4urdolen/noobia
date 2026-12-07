#!/usr/bin/env python3
"""Offline unit tests for Lynx GNSS kernel modules loader (Item 16)."""

import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "lynx-gnss-modules.sh"
INITD = HERE / "lynx-gnss-modules.initd"


class GnssModulesTest(unittest.TestCase):
    def test_shell_syntax_and_principle10_clean(self):
        for path in (SCRIPT, INITD):
            res = subprocess.run(["sh", "-n", str(path)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            text = path.read_text()
            for word in (r"\bpoweroff\b", r"\breboot\b", r"\bhalt\b", r"sysrq", r"/dev/watchdog", r"\brmmod\b"):
                self.assertIsNone(re.search(word, text, re.IGNORECASE),
                                  f"forbidden term {word} in {path.name}")

    def _make_env(self, root: Path, *, disable=False, has_deps=True,
                  batt_temp=32000, capacity=80, gauge_err=0):
        bin_dir = root / "bin"
        bin_dir.mkdir()
        mod_dir = root / "mods"
        mod_dir.mkdir()
        for m in ("connscp.ko", "gps_scp.ko", "gps_pwr.ko", "gps_drv_dl_v050.ko"):
            (mod_dir / m).write_bytes(b"mod")
        proc_mod = root / "proc_modules"
        if has_deps:
            proc_mod.write_text(
                "conninfra 1 0 - Live 0x0\nconnadp 1 0 - Live 0x0\n"
                "scp 1 0 - Live 0x0\nmtk_tinysys_ipi 1 0 - Live 0x0\n"
            )
        else:
            proc_mod.write_text("connadp 1 0 - Live 0x0\n")
        dev_root = root / "dev"
        dev_root.mkdir()
        gauge = root / "battery_snapshot"
        gauge.write_text(
            f"temperature_millidegrees_celsius={batt_temp}\n"
            f"capacity_percent={capacity}\n"
            f"temperature_error={gauge_err}\n"
            "voltage_error=0\ncurrent_error=0\ncapacity_error=0\n"
        )
        calls_log = root / "calls.log"
        calls_log.write_text("")

        insmod = bin_dir / "insmod"
        insmod.write_text(
            "#!/bin/sh\n"
            f'echo "insmod $1" >> "{calls_log}"\n'
            'case "$1" in\n'
            f'  *connscp.ko) echo "connscp 1 0 - Live 0x0" >> "{proc_mod}" ;;\n'
            f'  *gps_scp.ko) echo "gps_scp 1 0 - Live 0x0" >> "{proc_mod}"; touch "{dev_root}/gps2scp" ;;\n'
            f'  *gps_pwr.ko) echo "gps_pwr 1 0 - Live 0x0" >> "{proc_mod}"; touch "{dev_root}/gps_pwr" ;;\n'
            f'  *gps_drv_dl_v050.ko) echo "gps_drv_dl_v050 1 0 - Live 0x0" >> "{proc_mod}"; touch "{dev_root}/gpsdl0" "{dev_root}/gpsdl1" "{dev_root}/gps_emi" ;;\n'
            'esac\n'
        )
        insmod.chmod(0o755)

        disable_flag = root / "gnss.disable"
        if disable:
            disable_flag.write_text("")

        env = {
            **os.environ,
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "LYNX_GNSS_DISABLE": str(disable_flag),
            "LYNX_GNSS_STATE": str(root / "gnss.state"),
            "LYNX_GNSS_MOD_DIR": str(mod_dir),
            "LYNX_PROC_MODULES": str(proc_mod),
            "LYNX_GAUGE_SNAPSHOT": str(gauge),
            "LYNX_DEV_ROOT": str(dev_root),
        }
        return env, calls_log, root / "gnss.state"

    def test_disable_switch_skips_all_loads(self):
        with tempfile.TemporaryDirectory() as td:
            env, calls, state = self._make_env(Path(td), disable=True)
            res = subprocess.run(["sh", str(SCRIPT), "--start"], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(calls.read_text().strip(), "")
            self.assertIn("status=disabled", state.read_text())

    def test_missing_conninfra_skips_safely(self):
        with tempfile.TemporaryDirectory() as td:
            env, calls, state = self._make_env(Path(td), has_deps=False)
            res = subprocess.run(["sh", str(SCRIPT), "--start"], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(calls.read_text().strip(), "")
            self.assertIn("missing_dep_conninfra", state.read_text())

    def test_thermal_and_battery_gates_refuse_load(self):
        for label, kwargs, expected in (
            ("warm", {"batt_temp": 41000}, "battery_warm_41000mC"),
            ("low_batt", {"capacity": 30}, "battery_low_30pct"),
            ("gauge_err", {"gauge_err": 1}, "gauge_temperature_error"),
        ):
            with self.subTest(case=label), tempfile.TemporaryDirectory() as td:
                env, calls, state = self._make_env(Path(td), **kwargs)
                res = subprocess.run(["sh", str(SCRIPT), "--start"], env=env, capture_output=True, text=True)
                self.assertNotEqual(res.returncode, 0)
                self.assertEqual(calls.read_text().strip(), "")
                self.assertIn(expected, state.read_text())

    def test_happy_path_loads_four_modules_in_exact_order(self):
        with tempfile.TemporaryDirectory() as td:
            env, calls, state = self._make_env(Path(td))
            res = subprocess.run(["sh", str(SCRIPT), "--start"], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            lines = calls.read_text().splitlines()
            self.assertEqual(len(lines), 4)
            self.assertIn("connscp.ko", lines[0])
            self.assertIn("gps_scp.ko", lines[1])
            self.assertIn("gps_pwr.ko", lines[2])
            self.assertIn("gps_drv_dl_v050.ko", lines[3])
            st = state.read_text()
            self.assertIn("status=ready", st)
            self.assertIn("gpsdl0,gpsdl1,gps_emi,gps_pwr,gps2scp", st)


if __name__ == "__main__":
    unittest.main()
