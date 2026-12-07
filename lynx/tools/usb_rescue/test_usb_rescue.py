#!/usr/bin/env python3
"""Offline unit tests for Lynx wired USB rescue path (Item 10)."""

import os
from pathlib import Path
import re
import subprocess
import tempfile
import unittest

HERE = Path(__file__).resolve().parent
SCRIPT = HERE / "lynx-usb-rescue.sh"
INITD = HERE / "lynx-usb-rescue.initd"


class UsbRescueTest(unittest.TestCase):
    def test_shell_syntax_and_principle10_clean(self):
        for path in (SCRIPT, INITD):
            res = subprocess.run(["sh", "-n", str(path)], capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            text = path.read_text()
            for word in (r"\bpoweroff\b", r"\breboot\b", r"\bhalt\b", r"sysrq", r"/dev/watchdog", r"\brmmod\b"):
                self.assertIsNone(re.search(word, text, re.IGNORECASE),
                                  f"forbidden term {word} in {path.name}")

    def _make_env(self, root: Path, *, disable=False, phy_bound=True,
                  xhci_loads=True, udc_name="11201000.usb0"):
        bin_dir = root / "bin"
        bin_dir.mkdir()
        mod_dir = root / "mods"
        mod_dir.mkdir()
        (mod_dir / "xhci-mtk-hcd.ko").write_bytes(b"xhci")
        (mod_dir / "mtu3.ko").write_bytes(b"mtu3")
        proc_mod = root / "proc_modules"
        proc_mod.write_text("phy_mtk_xsphy 81920 0 - Live 0x0\n")
        sys_root = root / "sys"
        (sys_root / "devices/platform/soc/11201000.usb0").mkdir(parents=True)
        (sys_root / "devices/platform/soc/11201000.usb0/mode").write_text("otg\n")
        (sys_root / "devices/platform/soc/11e43000.usb-phy0").mkdir(parents=True)
        if phy_bound:
            (sys_root / "devices/platform/soc/11e43000.usb-phy0/driver").write_text("mtk-xsphy\n")
        (sys_root / "class/udc/dummy_udc.0").mkdir(parents=True)
        (sys_root / "class/net").mkdir(parents=True)
        cfg_root = root / "configfs/usb_gadget"
        cfg_root.mkdir(parents=True)
        calls_log = root / "calls.log"
        calls_log.write_text("")

        # Fake insmod: records call, updates proc_modules and UDC when mtu3 loads
        insmod = bin_dir / "insmod"
        insmod.write_text(
            "#!/bin/sh\n"
            f'echo "insmod $1" >> "{calls_log}"\n'
            'case "$1" in\n'
            f'  *xhci-mtk-hcd.ko) {"echo xhci_mtk_hcd 1 0 - Live 0x0 >> " + str(proc_mod) if xhci_loads else "exit 1"} ;;\n'
            f'  *mtu3.ko) echo "mtu3 1 0 - Live 0x0" >> "{proc_mod}"; '
            f'{"mkdir -p " + str(sys_root / "class/udc" / udc_name) if udc_name else ":"}; '
            f'mkdir -p "{sys_root}/class/net/usb0" ;;\n'
            'esac\n'
        )
        insmod.chmod(0o755)

        ip_bin = bin_dir / "ip"
        ip_bin.write_text(f'#!/bin/sh\necho "ip $*" >> "{calls_log}"\n')
        ip_bin.chmod(0o755)

        sleep_bin = bin_dir / "sleep"
        sleep_bin.write_text("#!/bin/sh\nexit 0\n")
        sleep_bin.chmod(0o755)

        dropbear = bin_dir / "dropbear"
        dropbear.write_text(
            "#!/bin/sh\n"
            f'echo "dropbear $*" >> "{calls_log}"\n'
            'while [ $# -gt 0 ]; do\n'
            '  if [ "$1" = "-P" ]; then echo 99999 > "$2"; fi\n'
            '  shift\n'
            'done\n'
        )
        dropbear.chmod(0o755)

        host_key = root / "host_key"
        host_key.write_text("fake-key\n")
        disable_flag = root / "usb-rescue.disable"
        if disable:
            disable_flag.write_text("")

        env = {
            **os.environ,
            "PATH": f"{bin_dir}:{os.environ['PATH']}",
            "LYNX_USB_RESCUE_DISABLE": str(disable_flag),
            "LYNX_USB_RESCUE_STATE": str(root / "usb-rescue.state"),
            "LYNX_USB_RESCUE_PID": str(root / "dropbear.pid"),
            "LYNX_USB_MOD_DIR": str(mod_dir),
            "LYNX_PROC_MODULES": str(proc_mod),
            "LYNX_SYS_ROOT": str(sys_root),
            "LYNX_CONFIGFS_ROOT": str(cfg_root),
            "LYNX_DROPBEAR_BIN": str(dropbear),
            "LYNX_USB_HOST_KEY": str(host_key),
        }
        return env, calls_log, root / "usb-rescue.state", cfg_root / "lynx_rescue"

    def test_disable_switch_skips_everything(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            env, calls, state, gadget = self._make_env(root, disable=True)
            res = subprocess.run(["sh", str(SCRIPT), "--start"], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            self.assertEqual(calls.read_text().strip(), "")
            self.assertIn("status=disabled", state.read_text())
            self.assertFalse(gadget.exists())

    def test_xhci_gate_withholds_mtu3_when_xhci_absent(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            env, calls, state, gadget = self._make_env(root, xhci_loads=False)
            res = subprocess.run(["sh", str(SCRIPT), "--start"], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            log_text = calls.read_text()
            self.assertIn("xhci-mtk-hcd.ko", log_text)
            self.assertNotIn("mtu3.ko", log_text)
            self.assertIn("status=withheld reason=xhci_absent", state.read_text())
            self.assertFalse(gadget.exists())

    def test_happy_path_loads_in_order_binds_ncm_no_default_route_and_stops_cleanly(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            env, calls, state, gadget = self._make_env(root)
            res = subprocess.run(["sh", str(SCRIPT), "--start"], env=env, capture_output=True, text=True)
            self.assertEqual(res.returncode, 0, res.stderr)
            log_lines = calls.read_text().splitlines()
            xhci_idx = next(i for i, l in enumerate(log_lines) if "xhci-mtk-hcd.ko" in l)
            mtu3_idx = next(i for i, l in enumerate(log_lines) if "mtu3.ko" in l)
            self.assertLess(xhci_idx, mtu3_idx)
            self.assertNotIn("extcon", calls.read_text())
            self.assertNotIn("route", calls.read_text())
            self.assertEqual((gadget / "UDC").read_text().strip(), "11201000.usb0")
            self.assertEqual((gadget / "configs/c.1/MaxPower").read_text().strip(), "500")
            self.assertEqual((root / "sys/devices/platform/soc/11201000.usb0/mode").read_text().strip(), "device")
            self.assertIn("10.77.0.2:2222", calls.read_text())
            self.assertIn("status=ready", state.read_text())

            # Stop cleanly unbinds UDC and removes symlink without rmmod
            res_stop = subprocess.run(["sh", str(SCRIPT), "--stop"], env=env, capture_output=True, text=True)
            self.assertEqual(res_stop.returncode, 0, res_stop.stderr)
            self.assertEqual((gadget / "UDC").read_text().strip(), "")
            self.assertFalse((gadget / "configs/c.1/ncm.usb0").exists())
            self.assertIn("status=stopped", state.read_text())

    def test_failed_ip_write_still_records_state_line_and_initd_after_lynx_dropbear(self):
        self.assertIn("after lynx-dropbear", INITD.read_text())
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            env, _, state, _ = self._make_env(root)
            (root / "bin/ip").write_text("#!/bin/sh\nexit 1\n")
            res = subprocess.run(["sh", str(SCRIPT), "--start"], env=env, capture_output=True, text=True)
            self.assertNotEqual(res.returncode, 0)
            self.assertTrue(state.exists())
            self.assertIn("status=ip_failed", state.read_text())


if __name__ == "__main__":
    unittest.main()
