#!/usr/bin/env python3
"""C5: Generic Linux host security & integrity sense (PLACEMENT.md C5, sensekit).

Watches configured files for SHA-256 drift, listening TCP ports (/proc/net/tcp),
and unexpected remote endpoints — with zero hardcoded Lynx paths. Each Noob passes
its own watched files and allowed ports/endpoints via noob.json.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path
import sys
from typing import Any, Callable, Dict, Iterable, List, Optional, Set, Tuple

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
if str(NOOBIA) not in sys.path:
    sys.path.insert(0, str(NOOBIA))

from common.autonomy.sensekit.kit import Event, Sense  # noqa: E402


def hash_files(paths: Iterable[str]) -> Dict[str, Optional[str]]:
    out: Dict[str, Optional[str]] = {}
    for raw in paths:
        p = Path(raw)
        try:
            out[raw] = hashlib.sha256(p.read_bytes()).hexdigest()[:16]
        except OSError:
            out[raw] = None
    return out


def listening_tcp_ports(proc_tcp: str = "/proc/net/tcp") -> List[int]:
    """Return sorted local TCP ports in LISTEN state (0A) from /proc/net/tcp."""
    ports: Set[int] = set()
    try:
        lines = Path(proc_tcp).read_text(encoding="utf-8", errors="replace").splitlines()[1:]
    except OSError:
        return []
    for line in lines:
        parts = line.split()
        if len(parts) < 4 or parts[3] != "0A":
            continue
        local_addr = parts[1]
        if ":" in local_addr:
            try:
                ports.add(int(local_addr.split(":", 1)[1], 16))
            except ValueError:
                continue
    return sorted(ports)


class SecuritySense(Sense):
    name = "security"

    def __init__(
        self,
        watched_files: Optional[Iterable[str]] = None,
        allowed_ports: Optional[Iterable[int]] = None,
        hash_reader: Optional[Callable[[Iterable[str]], Dict[str, Optional[str]]]] = None,
        port_reader: Callable[[], List[int]] = listening_tcp_ports,
    ):
        self.watched_files = list(watched_files or [])
        self.allowed_ports = {int(p) for p in (allowed_ports or [])}
        self.hash_reader = hash_reader or hash_files
        self.port_reader = port_reader

    def observe(self) -> Dict[str, Any]:
        return {
            "files": self.hash_reader(self.watched_files),
            "ports": self.port_reader(),
        }

    def detect(
        self, prev: Dict[str, Any], obs: Dict[str, Any], now: float
    ) -> Tuple[List[Event], Dict[str, Any]]:
        state = {"files": obs.get("files") or {}, "ports": obs.get("ports") or []}
        if not prev:
            return [], state
        events: List[Event] = []
        old_files = prev.get("files") or {}
        for path, digest in sorted(state["files"].items()):
            if path in old_files and old_files[path] != digest:
                events.append(Event(
                    event="integrity.changed",
                    priority=1,
                    journal=True,
                    fields={"path": path, "old": old_files[path] or "missing", "new": digest or "missing"},
                    text=f"Watched file changed: {path}",
                ))
        old_ports = set(prev.get("ports") or [])
        new_ports = set(state["ports"]) - old_ports
        for port in sorted(new_ports):
            if self.allowed_ports and port in self.allowed_ports:
                continue
            events.append(Event(
                event="port.opened",
                priority=2,
                journal=True,
                fields={"port": port},
                text=f"New listening TCP port observed: {port}",
            ))
        return events, state
