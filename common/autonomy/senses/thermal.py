#!/usr/bin/env python3
"""C9: generic Linux thermal sense (PLACEMENT.md C9, sensekit).

Reads every ``/sys/class/thermal/thermal_zone*/temp`` (millidegrees C), takes the
hottest, and says so once per hot episode: ``thermal hot`` at or above ``hot_mc``,
re-armed only after cooling to ``rearm_mc`` (hysteresis), and ``thermal cooled`` then.
The first sample only sets the baseline. Battery and gauge stay with each Noob's own
reader (Lynx: ``lynx-status``); this is only the part every Linux board has.

Principle 10: this sense only reports. It never throttles, stops or reboots anything.
Thresholds default to Lynx's (42.0 C / 38.0 C); a Noob sets its own in noob.json
(``senses.thermal.hot_mc`` / ``rearm_mc``) or in the constructor.
"""
from __future__ import annotations

import glob
import os
from pathlib import Path
import sys
from typing import Any, Callable, Dict, List, Optional, Tuple

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
if str(NOOBIA) not in sys.path:
    sys.path.insert(0, str(NOOBIA))

from common.autonomy.sensekit.kit import Event, Sense  # noqa: E402

HOT_MC = 42000
REARM_MC = 38000
ZONES = "/sys/class/thermal/thermal_zone*"


def read_zones(pattern: str = ZONES) -> Dict[str, int]:
    """{zone type or name: millidegrees} for every readable zone; unreadable zones are skipped."""
    out: Dict[str, int] = {}
    for zone in sorted(glob.glob(pattern)):
        try:
            mc = int(Path(zone, "temp").read_text().strip())
        except (OSError, ValueError):
            continue
        try:
            kind = Path(zone, "type").read_text().strip() or Path(zone).name
        except OSError:
            kind = Path(zone).name
        key, n = kind, 2
        while key in out:
            key, n = f"{kind}#{n}", n + 1
        out[key] = mc
    return out


class ThermalSense(Sense):
    name = "thermal"

    def __init__(self, hot_mc: int = HOT_MC, rearm_mc: int = REARM_MC,
                 read_fn: Callable[[], Dict[str, int]] = read_zones):
        if rearm_mc >= hot_mc:
            raise ValueError("rearm_mc must be below hot_mc")
        self.hot_mc, self.rearm_mc, self.read_fn = int(hot_mc), int(rearm_mc), read_fn

    def observe(self) -> Dict[str, Any]:
        zones = self.read_fn()
        if not zones:
            return {"zones": {}, "max_mc": None, "zone": None}
        zone = max(zones, key=zones.get)
        return {"zones": zones, "max_mc": zones[zone], "zone": zone}

    def detect(self, prev: Dict[str, Any], obs: Dict[str, Any], now: float
               ) -> Tuple[List[Event], Dict[str, Any]]:
        state = dict(prev)
        mc = obs.get("max_mc")
        if mc is None:                       # no readable zone: say nothing, keep the state
            return [], state
        events: List[Event] = []
        if "hot" not in state:               # baseline
            state["hot"] = mc >= self.hot_mc
            return events, state
        if not state["hot"] and mc >= self.hot_mc:
            state["hot"] = True
            events.append(Event(event="hot", priority=1, fields={"max_mc": mc, "zone": obs["zone"]},
                                text=f"hottest zone {obs['zone']} at {mc / 1000:.1f} C"))
        elif state["hot"] and mc <= self.rearm_mc:
            state["hot"] = False
            events.append(Event(event="cooled", priority=0, fields={"max_mc": mc, "zone": obs["zone"]},
                                text=f"cooled to {mc / 1000:.1f} C"))
        return events, state
