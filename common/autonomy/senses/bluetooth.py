#!/usr/bin/env python3
"""C10: generic Linux Bluetooth sense, ``bluetooth device.discovered`` (PLACEMENT.md C10, sensekit).

Passive: it never scans. It reads what bluetoothd already knows (D-Bus ObjectManager, one
bounded ``dbus-send`` call) and reports a device the first time it appears: found by
someone else's on-demand scan, by a device connecting, or by a pairing. The first sample
only remembers who is already there. Works on any BlueZ host (Lynx's S14 sense, LNX-30,
moved here 2026-12-21).

Names and addresses come from radio packets anyone can send: untrusted text (Rose's
rule 6), cleaned to printable ASCII before it reaches a sense line.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys
from typing import Any, Callable, Dict, List, Tuple

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
if str(NOOBIA) not in sys.path:
    sys.path.insert(0, str(NOOBIA))

from common.autonomy.sensekit.kit import Event, Sense  # noqa: E402

MAX_KNOWN = 1000


def clean(text: str) -> str:
    """Untrusted radio text: printable ASCII only, no quotes, at most 40 characters."""
    return re.sub(r"[^ -~]|[\"\\]", "", str(text))[:40].strip()


DBUS_SOCK = Path("/run/dbus/system_bus_socket")
DBUS = ["dbus-send", "--system", "--print-reply", "--dest=org.bluez", "/",
        "org.freedesktop.DBus.ObjectManager.GetManagedObjects"]
_OBJ = re.compile(r'^\s*object path "([^"]+)"')
_KEY = re.compile(r'^\s*string "([A-Za-z]+)"\s*$')
_VAL = re.compile(r'^\s*variant\s+(string|boolean|int16|uint16|int32|uint32|byte)\s+"?(.*?)"?\s*$')
KEEP = {"Address", "AddressType", "Name", "Alias", "RSSI", "Paired", "Connected", "Trusted",
        "Icon", "Class", "Appearance", "Powered", "Discovering"}


def parse_objects(text: str) -> dict:
    """object path -> {property: value} for the simple-typed properties we keep."""
    objs, cur, key = {}, None, None
    for line in text.splitlines():
        m = _OBJ.match(line)
        if m:
            cur = objs.setdefault(m.group(1), {})
            key = None
            continue
        m = _KEY.match(line)
        if m and cur is not None:
            key = m.group(1)
            continue
        m = _VAL.match(line)
        if m and cur is not None and key in KEEP:
            kind, val = m.groups()
            if kind == "boolean":
                val = val == "true"
            elif kind != "string":
                try:
                    val = int(val)
                except ValueError:
                    pass
            cur.setdefault(key, val)
            key = None
    return objs


def devices(objs: dict) -> dict:
    """address -> properties, for device objects (…/hciN/dev_XX_XX…)."""
    out = {}
    for path, props in objs.items():
        if "/dev_" in path and props.get("Address"):
            out[props["Address"].upper()] = props
    return out


def read_bluez() -> Dict[str, Any]:
    if not DBUS_SOCK.exists():
        return {"available": False, "devices": {}, "powered": False}
    r = subprocess.run(DBUS, capture_output=True, text=True, timeout=6)
    if r.returncode != 0:
        return {"available": False, "devices": {}, "powered": False}
    objs = parse_objects(r.stdout)
    adapter = next((p for k, p in objs.items() if re.fullmatch(r"/org/bluez/hci\d+", k)), {})
    return {"available": True, "devices": devices(objs), "powered": bool(adapter.get("Powered"))}


def describe(addr: str, p: dict) -> str:
    name = clean(p.get("Name") or p.get("Alias") or "")
    if name and name.replace("-", ":").upper() == addr:
        name = None
    kind = "Bluetooth LE" if p.get("AddressType") == "random" else "Bluetooth"
    bits = [f"a {kind} device" + (f" called \"{name[:40]}\"" if name else " with no name"),
            f"({addr})"]
    if isinstance(p.get("RSSI"), int):
        bits.append(f"at {p['RSSI']} dBm")
    if p.get("Connected"):
        bits.append("connected to me")
    return "I noticed " + " ".join(bits) + "."


class BluetoothSense(Sense):
    name = "bluetooth"

    def __init__(self, read_fn: Callable[[], Dict[str, Any]] = read_bluez):
        self.read_fn = read_fn

    def observe(self) -> Dict[str, Any]:
        return self.read_fn()

    def detect(self, prev: Dict[str, Any], obs: Dict[str, Any], now: float
               ) -> Tuple[List[Event], Dict[str, Any]]:
        if not obs.get("available", True):          # bluetoothd away: keep what we knew, say nothing
            return [], dict(prev)
        known = dict(prev.get("known", {}))
        events: List[Event] = []
        for addr, p in sorted(obs["devices"].items()):
            addr = clean(addr)
            if addr in known:
                continue
            if "known" in prev:
                events.append(Event(event="device.discovered", priority=5,
                                    fields={"addr": addr, "rssi": p.get("RSSI", ""),
                                            "type": clean(p.get("AddressType", "")),
                                            "connected": int(bool(p.get("Connected")))},
                                    text=describe(addr, p)))
            known[addr] = int(now)
        if len(known) > MAX_KNOWN:                  # bounded memory of strangers
            known = dict(sorted(known.items(), key=lambda kv: kv[1])[-MAX_KNOWN:])
        return events, {"known": known, "powered": obs["powered"]}
