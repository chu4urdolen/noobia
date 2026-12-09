#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Read-only hardware subsystem diagnostics for Lynx's physical peripherals: physical buttons (mtk-kpd Volume Down + IRQ count), NFC controller (NXP SN110T / /dev/nq-nci), USB gadget & link (usb0/ethtool), Bluetooth adapter, and GNSS/GPS status. Actions: buttons, nfc, usb, bluetooth, gnss, all.","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["buttons","nfc","usb","bluetooth","gnss","all"]}},"required":["action"],"additionalProperties":false},"timeout":15}
"""Drop-in read-only hardware peripheral probes for Lynx (Alpine Linux MT6983).

Works today and automatically surfaces live data as each hardware packet
(Volume Down, NFC Item 17, USB NCM Day 2, Bluetooth Day 3, GNSS Day 4) is loaded.
Strictly read-only: never loads modules, never writes sysfs, never opens devices RW.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys


def _run(cmd: list[str], timeout: float = 4.0) -> tuple[int, str, str]:
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
        return r.returncode, r.stdout, r.stderr
    except FileNotFoundError:
        return 127, "", f"missing:{cmd[0]}"
    except subprocess.TimeoutExpired:
        return 124, "", f"timeout:{cmd[0]}"
    except Exception as exc:
        return 1, "", str(exc)


def _loaded_modules(proc_modules: str = "/proc/modules") -> set[str]:
    try:
        return {l.split()[0] for l in Path(proc_modules).read_text(encoding="utf-8", errors="replace").splitlines() if l.strip()}
    except OSError:
        return set()


def parse_kpd_interrupts(text: str) -> dict[str, int]:
    counts: dict[str, int] = {}
    for line in text.splitlines():
        if "mtk-kpd" in line:
            parts = line.split()
            name = parts[-1]
            total = 0
            for x in parts[1:]:
                if not x.isdigit():
                    break
                total += int(x)
            counts[name] = total
    return counts


def action_buttons(proc_modules: str = "/proc/modules", proc_interrupts: str = "/proc/interrupts",
                   input_devices: str = "/proc/bus/input/devices") -> dict:
    mods = _loaded_modules(proc_modules)
    handler = ""
    try:
        txt = Path(input_devices).read_text(encoding="utf-8", errors="replace")
        m = re.search(r'N: Name="mtk-kpd".*?H: Handlers=([^\r\n]+)', txt, re.S)
        if m:
            handler = m.group(1).strip()
    except OSError:
        pass
    irqs = {}
    try:
        irqs = parse_kpd_interrupts(Path(proc_interrupts).read_text(encoding="utf-8", errors="replace"))
    except OSError:
        pass
    return {
        "ok": True,
        "subsystem": "buttons",
        "mtk_kpd_loaded": "mtk_kpd" in mods,
        "mtk_pmic_keys_loaded": "mtk_pmic_keys" in mods,
        "input_handler": handler or "absent",
        "irq_counts": irqs,
    }


def action_nfc(proc_modules: str = "/proc/modules") -> dict:
    mods = _loaded_modules(proc_modules)
    chipset = "unknown"
    for p in ("/proc/oplus_nfc/chipset", "/proc/device-tree/odm/nfc_chipset/chipset-21871"):
        if Path(p).is_file():
            try:
                chipset = Path(p).read_bytes().replace(b"\x00", b"").decode("ascii", "ignore").strip()
                break
            except OSError:
                pass
    return {
        "ok": True,
        "subsystem": "nfc",
        "chipset": chipset,
        "oplus_nfc_loaded": "oplus_nfc" in mods,
        "nfc_i2c_loaded": "nfc_i2c" in mods,
        "dev_nq_nci_present": Path("/dev/nq-nci").exists(),
        "state_file": Path("/run/lynx/nfc.state").read_text().strip() if Path("/run/lynx/nfc.state").is_file() else "none",
    }


def action_usb() -> dict:
    udc = []
    try:
        udc = sorted(os.listdir("/sys/class/udc"))
    except OSError:
        pass
    usb0_present = Path("/sys/class/net/usb0").exists()
    usb0_link = ""
    if usb0_present:
        rc, out, _ = _run(["ethtool", "usb0"], timeout=3.0)
        if rc == 0:
            for line in out.splitlines():
                if "Speed:" in line or "Link detected:" in line:
                    usb0_link += line.strip() + "; "
    return {
        "ok": True,
        "subsystem": "usb",
        "udc": udc,
        "usb0_present": usb0_present,
        "usb0_ethtool": usb0_link.strip() or ("absent" if not usb0_present else "unknown"),
    }


def action_bluetooth(proc_modules: str = "/proc/modules") -> dict:
    mods = _loaded_modules(proc_modules)
    hci = []
    try:
        hci = sorted(os.listdir("/sys/class/bluetooth"))
    except OSError:
        pass
    return {
        "ok": True,
        "subsystem": "bluetooth",
        "bt_drv_loaded": "bt_drv_6983" in mods,
        "hci_devices": hci,
    }


def action_gnss(proc_modules: str = "/proc/modules") -> dict:
    mods = _loaded_modules(proc_modules)
    gnss_mods = sorted(m for m in mods if "gps" in m or "gnss" in m)
    devs = [p for p in ("/dev/stpgps", "/dev/gps_emi", "/dev/gnss0") if Path(p).exists()]
    return {
        "ok": True,
        "subsystem": "gnss",
        "loaded_modules": gnss_mods,
        "devices": devs,
    }


def dispatch(req: dict) -> dict:
    action = str(req.get("action") or "").strip()
    if action == "buttons":
        return action_buttons()
    if action == "nfc":
        return action_nfc()
    if action == "usb":
        return action_usb()
    if action == "bluetooth":
        return action_bluetooth()
    if action == "gnss":
        return action_gnss()
    if action == "all":
        return {
            "ok": True,
            "action": "all",
            "buttons": action_buttons(),
            "nfc": action_nfc(),
            "usb": action_usb(),
            "bluetooth": action_bluetooth(),
            "gnss": action_gnss(),
        }
    return {"ok": False, "error": f"unknown action {action!r}"}


def main() -> int:
    try:
        raw = sys.stdin.read().strip()
        req = json.loads(raw) if raw else {}
        if not isinstance(req, dict):
            raise ValueError("input must be a JSON object")
        out = dispatch(req)
    except Exception as exc:
        out = {"ok": False, "error": str(exc)}
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
