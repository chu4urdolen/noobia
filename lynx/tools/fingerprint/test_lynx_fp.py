#!/usr/bin/env python3
"""Offline tests for lynx/tools/fingerprint/lynx-fp.sh (spec item 18)."""

import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "lynx-fp.sh"
PREREQS = ["olc", "oplus_bsp_tp_notify", "mtk_disp_notify", "spi_mt65xx", "mcDrvModule"]


class LynxFpTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lynx-fp-test-"))
        self.mod_dir = self.tmp / "mods"
        self.mod_dir.mkdir()
        (self.mod_dir / "oplus_fp_common.ko").write_bytes(b"fake")
        (self.mod_dir / "uff_fp_driver.ko").write_bytes(b"fake")
        self.proc_mods = self.tmp / "modules"
        self.proc_mods.write_text("".join(f"{m} 16384 0 - Live 0x0\n" for m in PREREQS))
        self.spi = self.tmp / "spi7.0"
        self.spi.mkdir()
        self.drivers = self.tmp / "drivers" / "fp_spi_driver"
        self.drivers.mkdir(parents=True)
        self.disable = self.tmp / "fp.disable"
        self.state = self.tmp / "fp.state"
        self.dev = self.tmp / "fingerprint_dev"
        self.log = self.tmp / "insmod.log"
        self.insmod = self.tmp / "fake-insmod"
        self.insmod.write_text(
            "#!/bin/sh\n"
            f'echo "$1" >> "{self.log}"\n'
            'base="$(basename "$1" .ko)"\n'
            f'echo "$base 16384 0 - Live 0x0" >> "{self.proc_mods}"\n'
            f'if [ "$base" = "uff_fp_driver" ]; then touch "{self.dev}"; '
            f'ln -s "{self.drivers}" "{self.spi}/driver"; fi\n'
            "exit 0\n")
        self.insmod.chmod(0o755)

    def run_sh(self, *args, insmod=None):
        env = dict(os.environ,
                   LYNX_FP_MOD_DIR=str(self.mod_dir), LYNX_FP_PROC_MODULES=str(self.proc_mods),
                   LYNX_FP_DISABLE_FILE=str(self.disable), LYNX_FP_STATE_FILE=str(self.state),
                   LYNX_FP_DEV_NODE=str(self.dev), LYNX_FP_SPI_DEV=str(self.spi),
                   LYNX_FP_INSMOD=str(insmod or self.insmod))
        return subprocess.run(["sh", str(SCRIPT), *args], capture_output=True, text=True, env=env)

    def test_syntax_and_principle_10(self):
        r = subprocess.run(["sh", "-n", str(SCRIPT)], capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stderr)
        code = "\n".join(l for l in SCRIPT.read_text().splitlines() if not l.lstrip().startswith("#"))
        self.assertIsNone(re.search(r"\b(reboot|poweroff|halt|shutdown|rmmod|rc-update)\b", code))

    def test_default_action_is_status_not_load(self):
        r = self.run_sh()
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(self.log.exists())
        self.assertIn("uff_fp_driver=unloaded", r.stdout)

    def test_disable_switch(self):
        self.disable.write_text("off\n")
        r = self.run_sh("--start")
        self.assertEqual(r.returncode, 0)
        self.assertFalse(self.log.exists())
        self.assertIn("status=disabled", self.state.read_text())

    def test_missing_spi_device_skips(self):
        self.spi.rmdir()
        r = self.run_sh("--start")
        self.assertEqual(r.returncode, 0)
        self.assertFalse(self.log.exists())
        self.assertIn("no_spi7.0", self.state.read_text())

    def test_each_missing_prerequisite_skips(self):
        for gone in PREREQS:
            self.proc_mods.write_text("".join(f"{m} 1 0 - Live 0x0\n" for m in PREREQS if m != gone))
            r = self.run_sh("--start")
            self.assertEqual(r.returncode, 0)
            self.assertFalse(self.log.exists(), gone)
            self.assertIn(f"missing_{gone}", self.state.read_text())

    def test_insmod_failure_stops_before_second_module(self):
        bad = self.tmp / "bad-insmod"
        bad.write_text(f'#!/bin/sh\necho "$1" >> "{self.log}"\nexit 1\n')
        bad.chmod(0o755)
        r = self.run_sh("--start", insmod=bad)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(len(self.log.read_text().splitlines()), 1)
        self.assertIn("insmod_oplus_fp_common", self.state.read_text())

    def test_happy_path_order_and_status(self):
        r = self.run_sh("--start")
        self.assertEqual(r.returncode, 0, r.stderr)
        names = [Path(p).name for p in self.log.read_text().splitlines()]
        self.assertEqual(names, ["oplus_fp_common.ko", "uff_fp_driver.ko"])
        self.assertIn("status=loaded driver=fp_spi_driver dev=present", self.state.read_text())
        st = self.run_sh("--status")
        self.assertIn("oplus_fp_common=loaded uff_fp_driver=loaded spi7.0=present "
                      "driver=fp_spi_driver dev=present", st.stdout)
        again = self.run_sh("--start")  # idempotent: nothing loaded twice
        self.assertEqual(again.returncode, 0)
        self.assertEqual(len(self.log.read_text().splitlines()), 2)


if __name__ == "__main__":
    unittest.main()
