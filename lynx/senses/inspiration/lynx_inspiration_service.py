#!/usr/bin/env python3
"""Lynx Inspiration Sense Service (lynx-inspiration).

Every second, rolls a uniform random integer in [1, ODDS] (default 1..10000).
When it lands on 1 (average ~once every 2.8 hours), emits:

    NOOBIA P20 mood inspired roll=1 odds=10000 | A sudden spark of inspiration just struck you!

Sleeps quietly in power-saving mode (Principle 10) and writes inspectable state
to /run/lynx/inspiration.json.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import random
import signal
import syslog
import time
from typing import Any

ODDS = max(1, int(os.environ.get("LYNX_INSPIRATION_ODDS", "10000")))
INTERVAL_S = max(0.1, float(os.environ.get("LYNX_INSPIRATION_INTERVAL_S", "1.0")))
COOLDOWN_S = float(os.environ.get("LYNX_INSPIRATION_COOLDOWN_S", "300.0"))
POWER_MODE_PATH = Path(os.environ.get("LYNX_POWER_MODE", "/var/lib/noobia/power-mode"))
STATE_PATH = Path(os.environ.get("LYNX_INSPIRATION_STATE", "/run/lynx/inspiration.json"))

_RUNNING = True


def _handle_signal(_signum: int, _frame: Any) -> None:
    global _RUNNING
    _RUNNING = False


def is_power_saving(path: Path = POWER_MODE_PATH) -> bool:
    try:
        mode = path.read_text(encoding="utf-8").strip().lower()
        return mode.startswith("saving") or mode in ("power-saving", "powersave", "sleep")
    except OSError:
        return False


def emit_sense(priority: int, sense_name: str, event: str,
               fields: dict[str, Any], text: str) -> str:
    ftokens = " ".join(f"{k}={v}" for k, v in fields.items())
    line = f"NOOBIA P{int(priority)} {sense_name} {event} {ftokens} | {text}".strip()
    syslog.openlog("noobia-sense", 0, syslog.LOG_USER)
    try:
        syslog.syslog(syslog.LOG_NOTICE, line)
    finally:
        syslog.closelog()
    return line


class InspirationRoller:
    """1-in-N per-tick inspiration spark generator with power-saving and cooldown guard."""

    def __init__(self, *, odds: int = ODDS, cooldown_s: float = COOLDOWN_S,
                 rng: random.Random | None = None):
        self.odds = max(1, int(odds))
        self.cooldown_s = float(cooldown_s)
        self.rng = rng or random.SystemRandom()
        self.rolls = 0
        self.sparks = 0
        self.last_spark_ts = 0.0

    def step(self, now: float, *, power_saving: bool = False) -> tuple[bool, int]:
        if power_saving:
            return False, 0
        self.rolls += 1
        roll = self.rng.randint(1, self.odds)
        if roll == 1 and (now - self.last_spark_ts >= self.cooldown_s):
            self.sparks += 1
            self.last_spark_ts = now
            return True, roll
        return False, roll


def write_state(path: Path, payload: dict[str, Any]) -> None:
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
        tmp = path.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
        os.chmod(tmp, 0o644)
        os.replace(tmp, path)
    except OSError:
        pass


def run_loop() -> None:
    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)
    roller = InspirationRoller(odds=ODDS, cooldown_s=COOLDOWN_S)
    last_state_write = 0.0

    while _RUNNING:
        now = time.time()
        ps = is_power_saving()
        fired, roll = roller.step(now, power_saving=ps)
        if fired:
            emit_sense(
                20, "mood", "inspired",
                {"roll": roll, "odds": roller.odds},
                "A sudden spark of inspiration just struck you! Imagine a new tool or capability you would love to have: ask Dushich to build it if it is a small tool, or write it as a wish in your journal if it is bigger.",
            )
        if fired or (now - last_state_write >= 30.0):
            write_state(STATE_PATH, {
                "updated_at": round(now, 2),
                "odds": roller.odds,
                "rolls": roller.rolls,
                "sparks": roller.sparks,
                "last_spark_ts": round(roller.last_spark_ts, 2),
                "power_saving": ps,
            })
            last_state_write = now
        time.sleep(INTERVAL_S)


def main() -> int:
    ap = argparse.ArgumentParser(description="Lynx 1-in-10000/sec inspiration sense service")
    ap.add_argument("--once", action="store_true", help="Do one roll, print JSON, and exit")
    args = ap.parse_args()
    if args.once:
        roller = InspirationRoller(odds=ODDS)
        fired, roll = roller.step(time.time(), power_saving=is_power_saving())
        print(json.dumps({"ok": True, "roll": roll, "odds": ODDS, "inspired": fired}))
        return 0
    run_loop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
