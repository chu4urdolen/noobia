#!/usr/bin/env python3
"""Offline tests for lynx/tools/gpu/lynx-gpu.sh (spec item 19)."""

import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "lynx-gpu.sh"
PREREQS = ("irq_dbg mrdump tinysys_scmi oplus_bsp_mm_osvelte mtk_tinysys_ipi mtk_battery_oc_throttling "
           "mtk_low_battery_throttling mtk_pbm mediatek_drm system_heap mtk_mbox emi_mpu").split()
TIERS = {1: ["mtk_gpu_hal", "mtk_bp_thl"],
         2: ["mtk-ssc", "sspm_v3", "mtk_qos", "gpueb"],
         3: ["mtk_gpufreq_wrapper", "mtk_gpufreq_mt6983", "mtk_gpu_qos", "ged"],
         4: ["mali_prot_alloc_mt6983", "mali_mgm_mt6983", "mali_kbase_mt6983"]}


class LynxGpuTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lynx-gpu-test-"))
        self.mods = self.tmp / "mods"
        self.mods.mkdir()
        for names in TIERS.values():
            for n in names:
                (self.mods / f"{n}.ko").write_bytes(b"fake")
        self.proc = self.tmp / "modules"
        self.proc.write_text("".join(f"{m} 1 0 - Live 0x0\n" for m in PREREQS))
        self.fw = self.tmp / "mali_csffw.bin"
        self.fw.write_bytes(b"fw")
        self.state = self.tmp / "gpu.state"
        self.disable = self.tmp / "gpu.disable"
        self.dev = self.tmp / "mali0"
        self.log = self.tmp / "insmod.log"
        self.insmod = self.tmp / "insmod"
        self.insmod.write_text(
            "#!/bin/sh\n"
            f'echo "$1" >> "{self.log}"\n'
            'b="$(basename "$1" .ko | tr - _)"\n'
            f'echo "$b 1 0 - Live 0x0" >> "{self.proc}"\n'
            f'[ "$b" = mali_kbase_mt6983 ] && touch "{self.dev}"\n'
            "exit 0\n")
        self.insmod.chmod(0o755)

    def run_sh(self, *args, insmod=None):
        env = dict(os.environ, LYNX_GPU_MOD_DIR=str(self.mods), LYNX_GPU_FW_FILE=str(self.fw),
                   LYNX_GPU_PROC_MODULES=str(self.proc), LYNX_GPU_DISABLE_FILE=str(self.disable),
                   LYNX_GPU_STATE_FILE=str(self.state), LYNX_GPU_DEV_NODE=str(self.dev),
                   LYNX_GPU_INSMOD=str(insmod or self.insmod))
        return subprocess.run(["sh", str(SCRIPT), *args], capture_output=True, text=True, env=env)

    def loaded(self):
        return [Path(l).stem for l in self.log.read_text().splitlines()] if self.log.exists() else []

    def test_syntax_and_principle_10(self):
        self.assertEqual(subprocess.run(["sh", "-n", str(SCRIPT)]).returncode, 0)
        code = "\n".join(l for l in SCRIPT.read_text().splitlines() if not l.lstrip().startswith("#"))
        self.assertIsNone(re.search(r"\b(reboot|poweroff|halt|shutdown|rmmod|rc-update)\b|force_trigger_wdt", code))

    def test_default_is_status_and_loads_nothing(self):
        r = self.run_sh()
        self.assertEqual(r.returncode, 0)
        self.assertIn("tier1=0/2 tier2=0/4 tier3=0/4 tier4=0/3 firmware=present dev=absent", r.stdout)
        self.assertEqual(self.loaded(), [])

    def test_disable_switch(self):
        self.disable.write_text("x")
        self.assertEqual(self.run_sh("--tier", "1").returncode, 0)
        self.assertEqual(self.loaded(), [])
        self.assertIn("status=disabled", self.state.read_text())

    def test_missing_prereq_skips(self):
        self.proc.write_text("".join(f"{m} 1 0 - Live 0x0\n" for m in PREREQS if m != "mtk_pbm"))
        self.assertEqual(self.run_sh("--tier", "1").returncode, 0)
        self.assertEqual(self.loaded(), [])
        self.assertIn("missing_mtk_pbm", self.state.read_text())

    def test_tiers_cannot_be_skipped(self):
        self.assertEqual(self.run_sh("--tier", "3").returncode, 0)
        self.assertEqual(self.loaded(), [])
        self.assertIn("tier1_incomplete", self.state.read_text())

    def test_unknown_tier(self):
        self.assertEqual(self.run_sh("--tier", "5").returncode, 2)

    def test_tier4_needs_firmware(self):
        for t in (1, 2, 3):
            self.run_sh("--tier", str(t))
        self.fw.unlink()
        r = self.run_sh("--tier", "4")
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("missing_firmware", self.state.read_text())
        self.assertFalse(any(m.startswith("mali") for m in self.loaded()))

    def test_failure_stops_within_tier(self):
        bad = self.tmp / "bad"
        bad.write_text(f'#!/bin/sh\necho "$1" >> "{self.log}"\nexit 1\n')
        bad.chmod(0o755)
        r = self.run_sh("--tier", "1", insmod=bad)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self.loaded(), ["mtk_gpu_hal"])
        self.assertIn("insmod_mtk_gpu_hal", self.state.read_text())

    def test_full_order_in_four_steps_and_idempotent(self):
        for t in (1, 2, 3, 4):
            r = self.run_sh("--tier", str(t))
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self.loaded(), sum(TIERS.values(), []))
        self.assertIn("status=tier4_loaded dev=present", self.state.read_text())
        self.assertIn("tier1=2/2 tier2=4/4 tier3=4/4 tier4=3/3 firmware=present dev=present", self.run_sh().stdout)
        self.run_sh("--tier", "4")
        self.assertEqual(len(self.loaded()), 13)


if __name__ == "__main__":
    unittest.main()
