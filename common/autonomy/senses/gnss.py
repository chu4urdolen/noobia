#!/usr/bin/env python3
"""Generic GNSS sense from gpsd: ``gnss fix.gained`` / ``gnss fix.lost``.

It tells that the sky is visible, never where: the position is not read into the observation, the state or a sense line.
Indoors a fix comes and goes, so a change counts only after three equal samples in a row.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import socket
import sys
import time
from typing import Any, Dict, Iterable

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
if str(NOOBIA) not in sys.path:
    sys.path.insert(0, str(NOOBIA))

from common.autonomy.sensekit.kit import Event, Sense  # noqa: E402

STEADY = 3


def summarise(lines: Iterable[str]) -> Dict[str, Any]:
    """Fix and satellite counts from gpsd's JSON lines; stops as soon as both are known."""
    out: Dict[str, Any] = {}
    for line in lines:
        try:
            row = json.loads(line)
        except ValueError:
            continue
        if row.get("class") == "TPV":
            out["fix"] = int(row.get("mode") or 0) >= 2
        elif row.get("class") == "SKY" and "satellites" in row:
            out["seen"] = len(row["satellites"])
            out["used"] = sum(bool(s.get("used")) for s in row["satellites"])
        if "fix" in out and "seen" in out:
            break
    if "fix" not in out:
        raise RuntimeError("gpsd reports no receiver")
    return out


def read_gpsd(address=("127.0.0.1", 2947), seconds: float = 6.0) -> Dict[str, Any]:
    def lines():
        end = time.monotonic() + seconds
        with socket.create_connection(address, timeout=3) as link:
            link.sendall(b'?WATCH={"enable":true,"json":true};\n')
            rest = b""
            while time.monotonic() < end:
                try:
                    data = link.recv(8192)
                except socket.timeout:
                    continue
                if not data:
                    return
                *whole, rest = (rest + data).split(b"\n")
                yield from (w.decode("utf-8", "replace") for w in whole)
    return summarise(lines())


class GnssSense(Sense):
    name = "gnss"

    def __init__(self, reader=read_gpsd):
        self.reader = reader

    def observe(self):
        return self.reader()

    def detect(self, prev, obs, now):
        same = prev.get("streak", 0) + 1 if prev.get("last") == obs["fix"] else 1
        state = {"last": obs["fix"], "streak": min(same, STEADY), "fix": prev.get("fix"), "seen": obs.get("seen")}
        if same < STEADY or obs["fix"] == prev.get("fix"):
            return [], state
        state["fix"] = obs["fix"]
        if prev.get("fix") is None and not obs["fix"]:       # the first steady answer is "no fix": nothing has changed
            return [], state
        counts = {k: obs[k] for k in ("seen", "used") if k in obs}
        if obs["fix"]:
            return [Event("fix.gained", counts, "The satellites give a position again", priority=1)], state
        return [Event("fix.lost", counts, "The satellites no longer give a position", priority=1)], state
