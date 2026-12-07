#!/usr/bin/env python3
"""Offline unit tests for Lynx Volume Down button (Item 13: mtk-kpd.ko only)."""

import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "lynx-keys.sh"
INITD = HERE / "lynx-keys.initd"


class KeysTest(unittest.TestCase):
    def test_shell_syntax_and_principle10_clean_and_no_pmic_keys(self):
        for path in (SCRIPT, INITD):
            res = subprocess.run(["sh", "-n", str(path)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            text = path.read_text()
            for word in (r"\bpoweroff\b", r"\breboot\b", r"\bhalt\b", r"sysrq", r"/dev/watchdog", r"\brmmod\b"):
                self.assertIsNone(re.search(word, text, re.IGNORECASE),
                                  f"forbidden term {word} in {path.name}")
            # Must never load mtk-pmic-keys.ko (PMIC LP-reset register write hazard, #1073)
            self.assertNotIn("insmod \"$MOD_DIR/mtk-pmic-keys.ko\"", text)
            self.assertNotIn("mtk-pmic-keys.ko\"", text)

    def _make_env(self, root: Path, *, disable=False, has_dep=True, kpd_loads=True):
        bin_dir = root / "bin"
        bin_dir.mkdir()
        mod_dir = root / "mods"
        mod_dir.mkdir()
        (mod_dir / "mtk-kpd.ko").write_bytes(b"kpd")
        proc_mod = root / "proc_modules"
        proc_mod.write_text("oplus_project 28672 1 - Live 0x0\n" if has_dep else "")
        proc_input = root / "proc_input"
        proc_input.write_text('N: Name="touchpanel"\n')
        calls_log = root / "calls.log"
        calls_log.write_text("")

        insmod = bin_dir / "insmod"
        insmod.write_text(
            "#!/bin/sh\n"
            f'echo "insmod $1" >> "{calls_log}"\n'
            'case "$1" in\n'
            f'  *mtk-kpd.ko) {"echo mtk_kpd 1 0 - Live 0x0 >> " + str(proc_mod) + "; echo N: Name=\\\"mtk-kpd\\\" >> " + str(proc_input) if kpd_loads else "exit 1"} ;;\n'
            '  *) exit 1 ;;\n'
            'esac\n'
        )
        insmod.chmod(0o755)

        disable_flag = root / "keys.disable"
        if disable:
            disable_flag.write_text("")

        env = {
            **os.environ,
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "LYNX_KEYS_DISABLE": str(disable_flag),
            "LYNX_KEYS_STATE": str(root / "keys.state"),
            "LYNX_KEYS_MOD_DIR": str(mod_dir),
            "LYNX_PROC_MODULES": str(proc_mod),
            "LYNX_PROC_INPUT": str(proc_input),
        }
        return env, calls_log, root / "keys.state"

    def test_disable_switch_skips_load(self):
        with tempfile.TemporaryDirectory() as td:
            env, calls, state = self._make_env(Path(td), disable=True)
            res = subprocess.run(["sh", str(SCRIPT), "--start"], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(calls.read_text().strip(), "")
            self.assertIn("status=disabled", state.read_text())

    def test_missing_oplus_project_skips_safely(self):
        with tempfile.TemporaryDirectory() as td:
            env, calls, state = self._make_env(Path(td), has_dep=False)
            res = subprocess.run(["sh", str(SCRIPT), "--start"], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(calls.read_text().strip(), "")
            self.assertIn("missing_dep_oplus_project", state.read_text())

    def test_kpd_insmod_failure_records_state(self):
        with tempfile.TemporaryDirectory() as td:
            env, calls, state = self._make_env(Path(td), kpd_loads=False)
            res = subprocess.run(["sh", str(SCRIPT), "--start"], env=env, capture_output=True, text=True)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("mtk_kpd_insmod_failed", state.read_text())

    def test_happy_path_loads_only_mtk_kpd(self):
        with tempfile.TemporaryDirectory() as td:
            env, calls, state = self._make_env(Path(td))
            res = subprocess.run(["sh", str(SCRIPT), "--start"], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            lines = calls.read_text().splitlines()
            self.assertEqual(len(lines), 1)
            self.assertIn("mtk-kpd.ko", lines[0])
            st = state.read_text()
            self.assertIn("status=ready", st)
            self.assertIn("input_kpd=present", st)


if __name__ == "__main__":
    unittest.main()
