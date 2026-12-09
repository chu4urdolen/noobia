#!/usr/bin/env python3
"""Offline unit tests for Lynx MT6685 hardware clock (Item 11)."""

import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "lynx-rtc.sh"
INITD = HERE / "lynx-rtc.initd"


class RtcMt6685Test(unittest.TestCase):
    def test_shell_syntax_and_principle10_clean(self):
        for path in (SCRIPT, INITD):
            res = subprocess.run(["sh", "-n", str(path)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            text = path.read_text()
            for word in (r"\bpoweroff\b", r"\breboot\b", r"\bhalt\b", r"sysrq", r"/dev/watchdog", r"\brmmod\b", r"wakealarm"):
                self.assertIsNone(re.search(word, text, re.IGNORECASE),
                                  f"forbidden term {word} in {path.name}")

    def _make_env(self, root: Path, *, disable=False, has_deps=True,
                  sys_epoch=1796652600, rtc_epoch=1796652500,
                  bootmode: int | None = 0, truncate_atag=False):
        import struct
        bin_dir = root / "bin"
        bin_dir.mkdir()
        mod_dir = root / "mods"
        mod_dir.mkdir()
        (mod_dir / "rtc-mt6685.ko").write_bytes(b"rtc")
        atag_boot = root / "atag_boot"
        if bootmode is not None:
            if truncate_atag:
                atag_boot.write_bytes(struct.pack("<II", 4, 0x54410001))
            else:
                atag_boot.write_bytes(struct.pack("<III", 4, 0x54410001, bootmode))
        proc_mod = root / "proc_modules"
        if has_deps:
            proc_mod.write_text("mt6685_core 16384 0 - Live 0x0\naee_aed 86016 1 - Live 0x0\n")
        else:
            proc_mod.write_text("mt6685_core 16384 0 - Live 0x0\n")
        sys_root = root / "sys"
        (sys_root / "bus/platform/devices/mt6685-rtc").mkdir(parents=True)
        (sys_root / "class/rtc").mkdir(parents=True)
        rtc_dev = root / "dev_rtc0"
        clock = root / "system_clock"
        clock.write_text(f"{sys_epoch}\n")
        calls_log = root / "calls.log"
        calls_log.write_text("")

        insmod = bin_dir / "insmod"
        insmod.write_text(
            "#!/bin/sh\n"
            f'echo "insmod $1" >> "{calls_log}"\n'
            f'echo "rtc_mt6685 16384 0 - Live 0x0" >> "{proc_mod}"\n'
            f'mkdir -p "{sys_root}/class/rtc/rtc0"\n'
            f'echo "{rtc_epoch}" > "{sys_root}/class/rtc/rtc0/since_epoch"\n'
            f'touch "{rtc_dev}"\n'
            # What the real kernel does (seen on Lynx 2026-12-09, hctosys=1): it sets the system clock from the chip at once.
            f'echo "{rtc_epoch}" > "{clock}"\n'
        )
        insmod.chmod(0o755)

        date_bin = bin_dir / "date"
        date_bin.write_text(
            "#!/bin/sh\n"
            f'case "$*" in "-u -s @"*) echo "date $*" >> "{calls_log}"; echo "${{3#@}}" > "{clock}" ;; *) cat "{clock}" ;; esac\n'
        )
        date_bin.chmod(0o755)

        hwclock_bin = bin_dir / "hwclock"
        hwclock_bin.write_text(f'#!/bin/sh\necho "hwclock $* at $(cat "{clock}")" >> "{calls_log}"\n')
        hwclock_bin.chmod(0o755)

        sleep_bin = bin_dir / "sleep"
        sleep_bin.write_text("#!/bin/sh\nexit 0\n")
        sleep_bin.chmod(0o755)

        disable_flag = root / "rtc.disable"
        if disable:
            disable_flag.write_text("")

        env = {
            **os.environ,
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "LYNX_RTC_DISABLE": str(disable_flag),
            "LYNX_RTC_STATE": str(root / "rtc.state"),
            "LYNX_RTC_MOD_DIR": str(mod_dir),
            "LYNX_PROC_MODULES": str(proc_mod),
            "LYNX_SYS_ROOT": str(sys_root),
            "LYNX_RTC_DEV": str(rtc_dev),
            "LYNX_ATAG_BOOT": str(atag_boot),
        }
        return env, calls_log, root / "rtc.state"

    def test_disable_switch_skips_module_load(self):
        with tempfile.TemporaryDirectory() as td:
            env, calls, state = self._make_env(Path(td), disable=True)
            res = subprocess.run(["sh", str(SCRIPT), "--start"], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(calls.read_text().strip(), "")
            self.assertIn("status=disabled", state.read_text())

    def test_missing_aee_aed_dependency_skips_safely(self):
        with tempfile.TemporaryDirectory() as td:
            env, calls, state = self._make_env(Path(td), has_deps=False)
            res = subprocess.run(["sh", str(SCRIPT), "--start"], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(calls.read_text().strip(), "")
            self.assertIn("missing_dep_aee_aed", state.read_text())

    def test_sane_rtc_restores_pre_2026_system_clock(self):
        with tempfile.TemporaryDirectory() as td:
            env, calls, state = self._make_env(Path(td), sys_epoch=120, rtc_epoch=1796652500)
            res = subprocess.run(["sh", str(SCRIPT), "--start"], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertIn("insmod", calls.read_text())
            self.assertNotIn("date ", calls.read_text())
            self.assertEqual((Path(td) / "system_clock").read_text().strip(), "1796652500")
            self.assertIn("sync=from_rtc", state.read_text())
            self.assertIn("restored=no", state.read_text())            # nothing sane to put back

    def test_unset_rtc_never_overwrites_sane_system_clock_and_seeds_rtc(self):
        with tempfile.TemporaryDirectory() as td:
            env, calls, state = self._make_env(Path(td), sys_epoch=1796652600, rtc_epoch=100)
            res = subprocess.run(["sh", str(SCRIPT), "--start"], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertNotIn("hwclock -s", calls.read_text())
            now = int((Path(td) / "system_clock").read_text())
            self.assertTrue(1796652600 <= now <= 1796652605, now)               # put back after the kernel's jump
            self.assertRegex(calls.read_text(), r"hwclock -w -u .* at 17966526")  # and the chip gets the right time, not its own
            self.assertIn("sync=to_rtc_seed", state.read_text())

    def test_wrong_but_plausible_chip_does_not_move_a_sane_clock(self):
        for chip in (1796652600 - 86400, 1796652600 + 86400 * 400):
            with self.subTest(chip=chip), tempfile.TemporaryDirectory() as td:
                env, calls, state = self._make_env(Path(td), sys_epoch=1796652600, rtc_epoch=chip)
                res = subprocess.run(["sh", str(SCRIPT), "--start"], env=env, capture_output=True, text=True)
                self.assertEqual(res.returncode, 0, res.stderr)
                now = int((Path(td) / "system_clock").read_text())
                self.assertTrue(1796652600 <= now <= 1796652605, now)
                self.assertIn("sync=to_rtc_seed", state.read_text())
                self.assertIn("restored=yes", state.read_text())       # the undone jump is on record

    def test_missing_hwclock_loads_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            env, calls, state = self._make_env(Path(td), sys_epoch=1796652600, rtc_epoch=100)
            (Path(td) / "bin" / "hwclock").unlink()
            env["PATH"] = f"{Path(td) / 'bin'}:/usr/bin:/bin"          # no sbin: no real hwclock either
            res = subprocess.run(["sh", str(SCRIPT), "--start"], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertNotIn("insmod", calls.read_text() if calls.exists() else "")
            self.assertIn("reason=missing_tool_hwclock", state.read_text())

    def test_second_start_with_loaded_module_changes_nothing(self):
        with tempfile.TemporaryDirectory() as td:
            env, calls, state = self._make_env(Path(td), sys_epoch=1796652600, rtc_epoch=1796652600)
            for _ in range(2):
                subprocess.run(["sh", str(SCRIPT), "--start"], env=env, check=True, capture_output=True)
            self.assertEqual(calls.read_text().count("insmod"), 1)
            self.assertNotIn("date ", calls.read_text())
            self.assertIn("sync=none", state.read_text())

    def test_sync_to_hw_refuses_pre_2026_system_clock(self):
        with tempfile.TemporaryDirectory() as td:
            env, calls, _ = self._make_env(Path(td), sys_epoch=100, rtc_epoch=100)
            subprocess.run(["sh", str(SCRIPT), "--start"], env=env, check=True, capture_output=True)
            calls.write_text("")
            res = subprocess.run(["sh", str(SCRIPT), "--sync-to-hw"], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertNotIn("hwclock -w", calls.read_text())

    def test_bootmode_8_9_missing_and_truncated_skip_insmod(self):
        for label, kwargs, expected_reason in (
            ("mode8", {"bootmode": 8}, "reason=charger_bootmode bootmode=8"),
            ("mode9", {"bootmode": 9}, "reason=charger_bootmode bootmode=9"),
            ("missing", {"bootmode": None}, "reason=bootmode_unreadable"),
            ("truncated", {"bootmode": 0, "truncate_atag": True}, "reason=bootmode_unreadable"),
        ):
            with self.subTest(case=label), tempfile.TemporaryDirectory() as td:
                env, calls, state = self._make_env(Path(td), **kwargs)
                res = subprocess.run(["sh", str(SCRIPT), "--start"], env=env, capture_output=True, text=True)
                self.assertEqual(res.returncode, 0, res.stderr)
                self.assertEqual(calls.read_text().strip(), "")
                self.assertIn(expected_reason, state.read_text())

    def test_initd_orders_before_lynx_time_sync_without_localmount(self):
        text = INITD.read_text()
        self.assertIn("before lynx-time-sync", text)
        self.assertNotIn("need localmount", text)


if __name__ == "__main__":
    unittest.main()
