#!/usr/bin/env python3
"""C2: Generic Linux LAN neighbor sense (PLACEMENT.md C2, sensekit).

Reads /proc/net/arp (works identically on BusyBox/Alpine and Debian/GNU) and
emits transition events when LAN peers appear or depart.
"""
from __future__ import annotations

import os
from pathlib import Path
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
if str(NOOBIA) not in sys.path:
    sys.path.insert(0, str(NOOBIA))

from common.autonomy.sensekit.kit import Event, Sense  # noqa: E402

ZERO_MAC = "00:00:00:00:00:00"


def read_arp_table(path: str = "/proc/net/arp") -> Dict[str, Dict[str, str]]:
    """Parse /proc/net/arp into {ip: {'mac': ..., 'iface': ...}} for complete entries."""
    peers: Dict[str, Dict[str, str]] = {}
    try:
        lines = Path(path).read_text(encoding="utf-8", errors="replace").splitlines()
    except OSError:
        return peers
    for line in lines[1:]:
        parts = line.split()
        if len(parts) < 6:
            continue
        ip, _hw, flags, mac, _mask, dev = parts[:6]
        if flags == "0x0" or mac.lower() == ZERO_MAC:
            continue
        peers[ip] = {"mac": mac.lower(), "iface": dev}
    return peers


class NetworkSense(Sense):
    name = "network"

    def __init__(
        self,
        arp_reader: Callable[[], Dict[str, Dict[str, str]]] = read_arp_table,
        known_names: Optional[Dict[str, str]] = None,
    ):
        self.arp_reader = arp_reader
        self.known_names = dict(known_names or {})

    def observe(self) -> Dict[str, Any]:
        return {"peers": self.arp_reader()}

    def detect(
        self, prev: Dict[str, Any], obs: Dict[str, Any], now: float
    ) -> Tuple[List[Event], Dict[str, Any]]:
        cur = obs.get("peers") or {}
        old = prev.get("peers")
        state = {"peers": cur}
        if not isinstance(old, dict):
            return [], state  # baseline first sample
        events: List[Event] = []
        for ip in sorted(set(cur) - set(old)):
            who = self.known_names.get(ip) or self.known_names.get(cur[ip].get("mac", "")) or ip
            events.append(Event(
                event="peer.appeared",
                priority=5,
                fields={"ip": ip, "mac": cur[ip].get("mac", ""), "iface": cur[ip].get("iface", "")},
                text=f"LAN peer appeared: {who}",
            ))
        for ip in sorted(set(old) - set(cur)):
            who = self.known_names.get(ip) or self.known_names.get(old[ip].get("mac", "")) or ip
            events.append(Event(
                event="peer.departed",
                priority=5,
                fields={"ip": ip, "mac": old[ip].get("mac", "")},
                text=f"LAN peer departed: {who}",
            ))
        return events, state
