#!/usr/bin/env python3
"""C1: Generic Linux Nexus reachability sense (PLACEMENT.md C1, sensekit).

Bounded TCP connect to Nexus (host/port from contact book or noob.json, never
hardcoded to Lynx). Transition-only with 2-failure hysteresis so flaps do not alarm.
"""
from __future__ import annotations

import os
from pathlib import Path
import socket
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple
from urllib.parse import urlparse

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
if str(NOOBIA) not in sys.path:
    sys.path.insert(0, str(NOOBIA))

from common.autonomy.noob import Noob  # noqa: E402
from common.autonomy.sensekit.kit import Event, Sense  # noqa: E402

FAIL_BEFORE_UNREACHABLE = 2
PROBE_TIMEOUT_S = 3.0


def resolve_nexus_target(noob: Optional[Noob] = None) -> Tuple[str, int]:
    """Resolve Nexus (host, port) from noob.json brain/aigel service URLs."""
    n = noob or Noob.load()
    for svc in ("brain", "aigel"):
        url = n.url(svc)
        if url:
            parsed = urlparse(url)
            if parsed.hostname and parsed.port:
                return parsed.hostname, int(parsed.port)
    raise RuntimeError("No Nexus service URL configured in noob.json")


def tcp_probe(host: str, port: int, timeout: float = PROBE_TIMEOUT_S) -> bool:
    try:
        with socket.create_connection((host, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


class NexusSense(Sense):
    name = "nexus"

    def __init__(
        self,
        host: Optional[str] = None,
        port: Optional[int] = None,
        noob: Optional[Noob] = None,
        probe_fn: Callable[[str, int], bool] = tcp_probe,
        fail_threshold: int = FAIL_BEFORE_UNREACHABLE,
    ):
        if host is None or port is None:
            r_host, r_port = resolve_nexus_target(noob)
            host = host or r_host
            port = port or r_port
        self.host = host
        self.port = int(port)
        self.probe_fn = probe_fn
        self.fail_threshold = max(1, int(fail_threshold))

    def observe(self) -> Dict[str, Any]:
        return {"host": self.host, "port": self.port, "up": bool(self.probe_fn(self.host, self.port))}

    def detect(
        self, prev: Dict[str, Any], obs: Dict[str, Any], now: float
    ) -> Tuple[List[Event], Dict[str, Any]]:
        state = dict(prev)
        up_now = bool(obs["up"])
        known = state.get("up") is not None
        events: List[Event] = []
        if not known:
            state["up"] = up_now
            state["fail_count"] = 0 if up_now else 1
            return events, state
        if up_now:
            state["fail_count"] = 0
            if not state.get("up"):
                state["up"] = True
                events.append(Event(
                    event="reachable",
                    priority=1,
                    fields={"host": obs["host"], "port": obs["port"]},
                    text=f"Nexus reachable at {obs['host']}:{obs['port']}",
                ))
        else:
            fails = int(state.get("fail_count", 0)) + 1
            state["fail_count"] = fails
            if state.get("up") and fails >= self.fail_threshold:
                state["up"] = False
                events.append(Event(
                    event="unreachable",
                    priority=1,
                    fields={"host": obs["host"], "port": obs["port"], "fails": fails},
                    text=f"Nexus unreachable at {obs['host']}:{obs['port']}",
                ))
        return events, state
