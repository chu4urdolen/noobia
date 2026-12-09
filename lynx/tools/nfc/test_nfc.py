#!/usr/bin/env python3
"""Offline unit tests for lynx/tools/nfc/lynx-nfc.sh (Item 17: NXP SN110T NFC)."""

import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "lynx-nfc.sh"
INITD = HERE / "lynx-nfc.initd"


class LynxNfcTest(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="lynx-nfc-test-"))
        self.mod_dir = self.tmp / "mods"
        self.mod_dir.mkdir()
        (self.mod_dir / "oplus_nfc.ko").write_bytes(b"fake-oplus-nfc")
        (self.mod_dir / "nfc_i2c.ko").write_bytes(b"fake-nfc-i2c")
        self.proc_mods = self.tmp / "modules"
        self.proc_mods.write_text("oplus_project 28672 0 - Live 0x0\ni2c_mt65xx 24576 0 - Live 0x0\n")
        self.disable = self.tmp / "nfc.disable"
        self.state = self.tmp / "nfc.state"
        self.dev_node = self.tmp / "nq-nci"
        self.chipset = self.tmp / "chipset"
        self.chipset.write_text("SN110T\n")
        self.insmod_log = self.tmp / "insmod.log"
        self.fake_insmod = self.tmp / "fake-insmod"
        self.fake_insmod.write_text(
            "#!/bin/sh\n"
            f'echo "$1" >> "{self.insmod_log}"\n'
            'base="$(basename "$1" .ko)"\n'
            f'echo "$base 16384 0 - Live 0x0" >> "{self.proc_mods}"\n'
            f'if [ "$base" = "nfc_i2c" ]; then touch "{self.dev_node}"; fi\n'
            "exit 0\n"
        )
        self.fake_insmod.chmod(0o755)

    def _run(self, *args, extra_env=None):
        env = dict(os.environ)
        env.update({
            "LYNX_NFC_MOD_DIR": str(self.mod_dir),
            "LYNX_NFC_PROC_MODULES": str(self.proc_mods),
            "LYNX_NFC_DISABLE_FILE": str(self.disable),
            "LYNX_NFC_STATE_FILE": str(self.state),
            "LYNX_NFC_DEV_NODE": str(self.dev_node),
            "LYNX_NFC_CHIPSET_PROC": str(self.chipset),
            "LYNX_NFC_INSMOD": str(self.fake_insmod),
        })
        if extra_env:
            env.update(extra_env)
        return subprocess.run(["sh", str(SCRIPT), *args], capture_output=True, text=True, env=env)

    def test_shell_syntax_and_principle_10(self):
        for p in (SCRIPT, INITD):
            r = subprocess.run(["sh", "-n", str(p)], capture_output=True, text=True)
            self.assertEqual(r.returncode, 0, r.stderr)
            text = p.read_text()
            self.assertIsNone(re.search(r"\b(reboot|poweroff|halt|shutdown|rmmod)\b",
                                        "\n".join(l for l in text.splitlines() if not l.lstrip().startswith("#"))))

    def test_disable_switch_skips_insmod(self):
        self.disable.write_text("off\n")
        r = self._run("--start")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(self.insmod_log.exists())
        self.assertIn("status=disabled", self.state.read_text())

    def test_missing_prerequisite_skips_safely(self):
        self.proc_mods.write_text("oplus_project 28672 0 - Live 0x0\n")
        r = self._run("--start")
        self.assertEqual(r.returncode, 0, r.stderr)
        self.assertFalse(self.insmod_log.exists())
        self.assertIn("missing_i2c_mt65xx", self.state.read_text())

    def test_insmod_failure_records_state(self):
        fail_insmod = self.tmp / "fail-insmod"
        fail_insmod.write_text("#!/bin/sh\nexit 1\n")
        fail_insmod.chmod(0o755)
        r = self._run("--start", extra_env={"LYNX_NFC_INSMOD": str(fail_insmod)})
        self.assertNotEqual(r.returncode, 0)
        self.assertIn("status=failed reason=insmod_oplus_nfc", self.state.read_text())

    def test_happy_path_loads_both_modules_in_order(self):
        r = self._run("--start")
        self.assertEqual(r.returncode, 0, r.stderr)
        loaded = self.insmod_log.read_text().splitlines()
        self.assertEqual([Path(p).name for p in loaded], ["oplus_nfc.ko", "nfc_i2c.ko"])
        self.assertIn("status=ready oplus_nfc=loaded nfc_i2c=loaded dev=present", self.state.read_text())
        st = self._run("--status")
        self.assertEqual(st.returncode, 0)
        self.assertIn("disabled=no oplus_nfc=loaded nfc_i2c=loaded dev=present chipset=SN110T", st.stdout)


if __name__ == "__main__":
    unittest.main()
