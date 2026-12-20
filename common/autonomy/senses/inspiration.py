#!/usr/bin/env python3
"""C6b: Generic creative-prompt inspiration sense (PLACEMENT.md C6, sensekit).

Rotates through a Noob's own configured list of creative prompts on a bounded
interval, pausing during power-saving quiescence (Principle 10).
"""
from __future__ import annotations

import os
from pathlib import Path
import sys
from typing import Any, Dict, List, Optional, Sequence, Tuple

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
if str(NOOBIA) not in sys.path:
    sys.path.insert(0, str(NOOBIA))

from common.autonomy.sensekit.kit import Event, Sense  # noqa: E402
from common.autonomy.senses.solitude import is_power_saving  # noqa: E402


class InspirationSense(Sense):
    name = "inspiration"

    def __init__(
        self,
        prompts: Sequence[str],
        power_mode_path: Optional[Path] = None,
        interval_s: float = 3600.0,
    ):
        self.prompts = [str(p).strip() for p in prompts if str(p).strip()]
        self.power_mode_path = Path(power_mode_path) if power_mode_path else None
        self.interval_s = float(interval_s)

    def observe(self) -> Dict[str, Any]:
        return {"saving": is_power_saving(self.power_mode_path)}

    def detect(
        self, prev: Dict[str, Any], obs: Dict[str, Any], now: float
    ) -> Tuple[List[Event], Dict[str, Any]]:
        state = dict(prev)
        if obs.get("saving") or not self.prompts:
            return [], state
        idx = int(state.get("index", 0)) % len(self.prompts)
        prompt = self.prompts[idx]
        state["index"] = (idx + 1) % len(self.prompts)
        return [Event(
            event="spark",
            priority=5,
            cooldown_s=self.interval_s,
            fields={"index": idx},
            text=prompt,
        )], state
