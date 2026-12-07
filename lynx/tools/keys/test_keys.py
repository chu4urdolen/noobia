#!/usr/bin/env python3
"""Offline unit tests for Lynx hardware buttons (Item 13)."""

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
    def test_shell_syntax_and_principle10_clean(self):
        for path in (SCRIPT, INITD):
            res = subprocess.run(["sh", "-n", str(path)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            text = path.read_text()
            for word in (r"\bpoweroff\b", r"\breboot\b", r"\bhalt\b", r"sysrq", r"/dev/watchdog", r"\brmmod\b"):
                self.assertIsNone(re.search(word, text, re.IGNORECASE),
                                  f"forbidden term {word} in {path.name}")

    def _make_env(self, root: Path, *, disable=False, has_deps=True,
                  kpd_loads=True, acpid_active=False):
        bin_dir = root / "bin"
        bin_dir.mkdir()
        mod_dir = root / "mods"
        mod_dir.mkdir()
        (mod_dir / "mtk-kpd.ko").write_bytes(b"kpd")
        (mod_dir / "mtk-pmic-keys.ko").write_bytes(b"pmic")
        proc_mod = root / "proc_modules"
        if has_deps:
            proc_mod.write_text("oplus_project 28672 1 - Live 0x0\nmtk_spmi_pmic 28672 0 - Live 0x0\n")
        else:
            proc_mod.write_text("mtk_spmi_pmic 28672 0 - Live 0x0\n")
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
            f'  *mtk-pmic-keys.ko) echo "mtk_pmic_keys 1 0 - Live 0x0" >> "{proc_mod}"; echo "N: Name=\\"mtk-pmic-keys\\"" >> "{proc_input}" ;;\n'
            'esac\n'
        )
        insmod.chmod(0o755)

        pgrep = bin_dir / "pgrep"
        pgrep.write_text(f"#!/bin/sh\nexit {0 if acpid_active else 1}\n")
        pgrep.chmod(0o755)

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

    def test_disable_switch_skips_all_loads(self):
        with tempfile.TemporaryDirectory() as td:
            env, calls, state = self._make_env(Path(td), disable=True)
            res = subprocess.run(["sh", str(SCRIPT), "--start"], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(calls.read_text().strip(), "")
            self.assertIn("status=disabled", state.read_text())

    def test_refuses_when_shutdown_daemon_active(self):
        with tempfile.TemporaryDirectory() as td:
            env, calls, state = self._make_env(Path(td), acpid_active=True)
            res = subprocess.run(["sh", str(SCRIPT), "--start"], env=env, capture_output=True, text=True)
            self.assertNotEqual(res.returncode, 0)
            self.assertEqual(calls.read_text().strip(), "")
            self.assertIn("reason=shutdown_daemon_active", state.read_text())

    def test_missing_oplus_project_skips_safely(self):
        with tempfile.TemporaryDirectory() as td:
            env, calls, state = self._make_env(Path(td), has_deps=False)
            res = subprocess.run(["sh", str(SCRIPT), "--start"], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(calls.read_text().strip(), "")
            self.assertIn("missing_dep_oplus_project", state.read_text())

    def test_kpd_failure_withholds_pmic_keys(self):
        with tempfile.TemporaryDirectory() as td:
            env, calls, state = self._make_env(Path(td), kpd_loads=False)
            res = subprocess.run(["sh", str(SCRIPT), "--start"], env=env, capture_output=True, text=True)
            self.assertNotEqual(res.returncode, 0)
            self.assertIn("mtk-kpd.ko", calls.read_text())
            self.assertNotIn("mtk-pmic-keys.ko", calls.read_text())
            self.assertIn("mtk_kpd_insmod_failed", state.read_text())

    def test_happy_path_loads_kpd_before_pmic_keys(self):
        with tempfile.TemporaryDirectory() as td:
            env, calls, state = self._make_env(Path(td))
            res = subprocess.run(["sh", str(SCRIPT), "--start"], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            lines = calls.read_text().splitlines()
            self.assertIn("mtk-kpd.ko", lines[0])
            self.assertIn("mtk-pmic-keys.ko", lines[1])
            st = state.read_text()
            self.assertIn("status=ready", st)
            self.assertIn("input_kpd=present", st)
            self.assertIn("input_pmic=present", st)


if __name__ == "__main__":
    unittest.main()
