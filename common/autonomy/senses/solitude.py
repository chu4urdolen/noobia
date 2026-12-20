#!/usr/bin/env python3
"""C6a: Generic quiet-time solitude sense (PLACEMENT.md C6, sensekit).

Watches a Noob's configured thought/view log mtime and power-mode file. When the
Noob has been quiet past `quiet_after_s` (and is not in power-saving quiescence),
emits a gentle solitude notice using the Noob's own configured words.
"""
from __future__ import annotations

import os
from pathlib import Path
import sys
import time
from typing import Any, Dict, List, Optional, Tuple

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
if str(NOOBIA) not in sys.path:
    sys.path.insert(0, str(NOOBIA))

from common.autonomy.sensekit.kit import Event, Sense  # noqa: E402


def is_power_saving(power_mode_path: Optional[Path]) -> bool:
    if not power_mode_path:
        return False
    try:
        return power_mode_path.read_text(encoding="utf-8", errors="ignore").strip().lower().startswith("saving")
    except OSError:
        return False


def file_age_s(path: Optional[Path], now: float) -> Optional[float]:
    if not path:
        return None
    try:
        return max(0.0, now - path.stat().st_mtime)
    except OSError:
        return None


class SolitudeSense(Sense):
    name = "solitude"

    def __init__(
        self,
        activity_path: Path,
        power_mode_path: Optional[Path] = None,
        quiet_after_s: float = 1800.0,
        cooldown_s: float = 1800.0,
        message: str = "It has been quiet for a while.",
    ):
        self.activity_path = Path(activity_path)
        self.power_mode_path = Path(power_mode_path) if power_mode_path else None
        self.quiet_after_s = float(quiet_after_s)
        self.cooldown_s = float(cooldown_s)
        self.message = message

    def observe(self) -> Dict[str, Any]:
        now = time.time()
        return {
            "saving": is_power_saving(self.power_mode_path),
            "quiet_s": file_age_s(self.activity_path, now),
        }

    def detect(
        self, prev: Dict[str, Any], obs: Dict[str, Any], now: float
    ) -> Tuple[List[Event], Dict[str, Any]]:
        state = dict(prev)
        if obs.get("saving"):
            return [], state
        quiet_s = obs.get("quiet_s")
        if quiet_s is None or quiet_s < self.quiet_after_s:
            return [], state
        return [Event(
            event="quiet",
            priority=5,
            cooldown_s=self.cooldown_s,
            fields={"quiet_min": int(quiet_s // 60)},
            text=self.message,
        )], state
