#!/usr/bin/env python3
"""C3: Generic Linux netwatch sense (PLACEMENT.md C3, sensekit).

Watches default route, DNS resolvers (/etc/resolv.conf), and optional wireless
SSID (`iw`, skipped cleanly on wired hosts like Argus). Pure Linux /proc + sysfs.
"""
from __future__ import annotations

import os
from pathlib import Path
import shutil
import subprocess
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
if str(NOOBIA) not in sys.path:
    sys.path.insert(0, str(NOOBIA))

from common.autonomy.sensekit.kit import Event, Sense  # noqa: E402


def read_default_route(route_file: str = "/proc/net/route") -> Tuple[Optional[str], Optional[str]]:
    """Return (iface, gateway_ip) for the default IPv4 route, or (None, None)."""
    try:
        for line in Path(route_file).read_text(encoding="utf-8", errors="replace").splitlines()[1:]:
            parts = line.split()
            if len(parts) >= 3 and parts[1] == "00000000":
                gw_hex = parts[2]
                if len(gw_hex) == 8:
                    octets = [str(int(gw_hex[i:i + 2], 16)) for i in (6, 4, 2, 0)]
                    return parts[0], ".".join(octets)
                return parts[0], None
    except (OSError, ValueError):
        pass
    return None, None


def read_dns_servers(resolv_conf: str = "/etc/resolv.conf") -> List[str]:
    servers: List[str] = []
    try:
        for line in Path(resolv_conf).read_text(encoding="utf-8", errors="replace").splitlines():
            parts = line.strip().split()
            if len(parts) >= 2 and parts[0] == "nameserver":
                servers.append(parts[1])
    except OSError:
        pass
    return servers


def read_wifi_ssid(iface: Optional[str]) -> Optional[str]:
    if not iface or not shutil.which("iw"):
        return None
    try:
        out = subprocess.run(["iw", "dev", iface, "link"], capture_output=True, text=True, timeout=3).stdout
        for line in out.splitlines():
            s = line.strip()
            if s.startswith("SSID:"):
                return s.split(":", 1)[1].strip() or None
    except (OSError, subprocess.SubprocessError):
        pass
    return None


class NetwatchSense(Sense):
    name = "netwatch"

    def __init__(
        self,
        route_reader: Callable[[], Tuple[Optional[str], Optional[str]]] = read_default_route,
        dns_reader: Callable[[], List[str]] = read_dns_servers,
        ssid_reader: Callable[[Optional[str]], Optional[str]] = read_wifi_ssid,
    ):
        self.route_reader = route_reader
        self.dns_reader = dns_reader
        self.ssid_reader = ssid_reader

    def observe(self) -> Dict[str, Any]:
        iface, gw = self.route_reader()
        return {
            "iface": iface,
            "gateway": gw,
            "dns": self.dns_reader(),
            "ssid": self.ssid_reader(iface),
        }

    def detect(
        self, prev: Dict[str, Any], obs: Dict[str, Any], now: float
    ) -> Tuple[List[Event], Dict[str, Any]]:
        state = dict(obs)
        if not prev:
            return [], state
        events: List[Event] = []
        if (prev.get("iface"), prev.get("gateway")) != (obs.get("iface"), obs.get("gateway")):
            events.append(Event(
                event="route.changed",
                priority=2 if not obs.get("gateway") else 3,
                fields={"iface": obs.get("iface") or "none", "gateway": obs.get("gateway") or "none"},
                text=f"Default route changed to {obs.get('iface') or 'none'} via {obs.get('gateway') or 'none'}",
            ))
        if prev.get("dns") != obs.get("dns"):
            events.append(Event(
                event="dns.changed",
                priority=3,
                fields={"dns": ",".join(obs.get("dns") or []) or "none"},
                text=f"DNS resolvers changed: {', '.join(obs.get('dns') or []) or 'none'}",
            ))
        if prev.get("ssid") != obs.get("ssid") and (prev.get("ssid") or obs.get("ssid")):
            events.append(Event(
                event="ssid.changed",
                priority=3,
                fields={"ssid": obs.get("ssid") or "none"},
                text=f"Wi-Fi SSID changed to {obs.get('ssid') or 'disconnected'}",
            ))
        return events, state
