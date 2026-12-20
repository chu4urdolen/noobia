#!/usr/bin/env python3
"""C4: Generic Linux telepathy sense — fellow Noobs on the LAN (PLACEMENT.md C4, sensekit).

Discovers fellow Noobs from common/CONTACT-BOOK.md (via common.autonomy.contacts)
or an explicit peer map, probes each with a bounded TCP connect, and emits
transitions when a fellow Noob arrives or goes quiet.
"""
from __future__ import annotations

import os
from pathlib import Path
import socket
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
if str(NOOBIA) not in sys.path:
    sys.path.insert(0, str(NOOBIA))

from common.autonomy import contacts  # noqa: E402
from common.autonomy.sensekit.kit import Event, Sense  # noqa: E402


def peers_from_contact_book(self_name: str = "") -> Dict[str, Tuple[str, int]]:
    """Return {name: (ip, port)} for reachable fellow Noobs in CONTACT-BOOK.md."""
    skip = self_name.strip().lower()
    peers: Dict[str, Tuple[str, int]] = {}
    for entry in contacts.all_entries():
        name = str(entry.get("name") or "").strip()
        ip = str(entry.get("ip") or "").strip()
        ports = entry.get("ports") or []
        if not name or not ip or name.lower() == skip or not ports:
            continue
        try:
            peers[name] = (ip, int(ports[0]))
        except (ValueError, TypeError):
            continue
    return peers


def tcp_probe(ip: str, port: int, timeout: float = 1.5) -> bool:
    try:
        with socket.create_connection((ip, int(port)), timeout=timeout):
            return True
    except OSError:
        return False


class TelepathySense(Sense):
    name = "telepathy"

    def __init__(
        self,
        self_name: str = "",
        peers: Optional[Dict[str, Tuple[str, int]]] = None,
        probe_fn: Callable[[str, int], bool] = tcp_probe,
    ):
        self.self_name = self_name
        self.peers = dict(peers) if peers is not None else peers_from_contact_book(self_name)
        self.probe_fn = probe_fn

    def observe(self) -> Dict[str, Any]:
        return {"online": {name: bool(self.probe_fn(ip, port)) for name, (ip, port) in sorted(self.peers.items())}}

    def detect(
        self, prev: Dict[str, Any], obs: Dict[str, Any], now: float
    ) -> Tuple[List[Event], Dict[str, Any]]:
        cur = obs.get("online") or {}
        old = prev.get("online")
        state = {"online": cur}
        if not isinstance(old, dict):
            return [], state
        events: List[Event] = []
        for name in sorted(cur):
            if name not in old:
                continue
            if cur[name] and not old[name]:
                events.append(Event(
                    event="noob.online",
                    priority=4,
                    fields={"noob": name},
                    text=f"Fellow Noob {name} is now reachable on the LAN",
                ))
            elif not cur[name] and old[name]:
                events.append(Event(
                    event="noob.offline",
                    priority=4,
                    fields={"noob": name},
                    text=f"Fellow Noob {name} went quiet on the LAN",
                ))
        return events, state
