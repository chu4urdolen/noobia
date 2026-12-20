#!/usr/bin/env python3
"""C8: generic Linux Wi-Fi sense (PLACEMENT.md C8, sensekit).

Carrier from ``/sys/class/net/<iface>/carrier``; signal and SSID from a bounded,
read-only ``iw dev <iface> link`` (optional: without ``iw`` only the carrier is sensed).
Events, as Lynx's S3 sense: ``link.up`` / ``link.down`` on carrier change, and one
``rssi.low`` per weak episode (at or below -75 dBm, re-armed at -70 dBm or better).
The first sample only sets the baseline. A Noob with another reader of its link
(Lynx: ``lynx-status``) passes its own ``carrier_fn``.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
if str(NOOBIA) not in sys.path:
    sys.path.insert(0, str(NOOBIA))

from common.autonomy.sensekit.kit import Event, Sense  # noqa: E402

RSSI_LOW_DBM = -75
RSSI_REARM_DBM = -70
_CONNECTED = re.compile(r"^Connected to ([0-9a-f:]{17}) \(on (\S+)\)", re.M)
_SIGNAL = re.compile(r"^\s*signal:\s*(-?\d+)\s*dBm", re.M)
_SSID = re.compile(r"^\s*SSID:\s*(.+?)\s*$", re.M)


def read_carrier(iface: str, root: str = "/sys/class/net") -> Optional[bool]:
    try:
        return Path(root, iface, "carrier").read_text().strip() == "1"
    except (OSError, ValueError):    # absent, or down (reading carrier of a down link fails)
        return False if Path(root, iface).exists() else None


def iw_link(iface: str, timeout: float = 5.0) -> Dict[str, Any]:
    out = {"signal_dbm": None, "ssid": None}
    binary = shutil.which("iw") or ("/usr/sbin/iw" if Path("/usr/sbin/iw").exists() else None)
    if not binary:
        return out
    try:
        text = subprocess.run([binary, "dev", iface, "link"], capture_output=True, text=True,
                              timeout=timeout).stdout
    except (OSError, subprocess.TimeoutExpired):
        return out
    if _CONNECTED.search(text):
        sig, ssid = _SIGNAL.search(text), _SSID.search(text)
        out["signal_dbm"] = int(sig.group(1)) if sig else None
        out["ssid"] = ssid.group(1) if ssid else None
    return out


class WifiSense(Sense):
    name = "wifi"

    def __init__(self, iface: str = "wlan0", low_dbm: int = RSSI_LOW_DBM, rearm_dbm: int = RSSI_REARM_DBM,
                 carrier_fn: Optional[Callable[[str], Optional[bool]]] = None,
                 link_fn: Optional[Callable[[str], Dict[str, Any]]] = None):
        if rearm_dbm <= low_dbm:
            raise ValueError("rearm_dbm must be above low_dbm")
        self.iface, self.low, self.rearm = iface, int(low_dbm), int(rearm_dbm)
        self.carrier_fn, self.link_fn = carrier_fn or read_carrier, link_fn or iw_link

    def observe(self) -> Dict[str, Any]:
        carrier = self.carrier_fn(self.iface)
        link = self.link_fn(self.iface) if carrier else {"signal_dbm": None, "ssid": None}
        return {"iface": self.iface, "carrier": carrier, **link}

    def detect(self, prev: Dict[str, Any], obs: Dict[str, Any], now: float
               ) -> Tuple[List[Event], Dict[str, Any]]:
        state = dict(prev)
        carrier = obs.get("carrier")
        if carrier is None:                         # no such interface: nothing to say
            return [], state
        events: List[Event] = []
        if "carrier" not in state:
            state["carrier"], state["rssi_armed"] = carrier, False
            return events, state
        if state["carrier"] != carrier:
            state["carrier"], state["rssi_armed"] = carrier, False
            if carrier:
                fields = {"iface": obs["iface"], **({"ssid": obs["ssid"]} if obs.get("ssid") else {})}
                events.append(Event(event="link.up", priority=1, fields=fields, text="Wi-Fi is back"))
            else:
                events.append(Event(event="link.down", priority=1, fields={"iface": obs["iface"]},
                                    text="Wi-Fi went down"))
        signal = obs.get("signal_dbm")
        if carrier and signal is not None:
            if state.get("rssi_armed") and signal >= self.rearm:
                state["rssi_armed"] = False
            if not state.get("rssi_armed") and signal <= self.low:
                state["rssi_armed"] = True
                events.append(Event(event="rssi.low", priority=1,
                                    fields={"signal": signal, "iface": obs["iface"]},
                                    text=f"Wi-Fi signal is weak ({signal} dBm)"))
        return events, state
