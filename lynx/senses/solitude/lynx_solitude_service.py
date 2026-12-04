#!/usr/bin/env python3
"""Lynx Solitude / Loneliness Sense Service (lynx-solitude).

Watches how long it has been since Lynx had social contact (someone speaking
to her, chatting with her over Forge talk / chat, or her sending a forge_say).
After `LONELY_AFTER_S` (default 900 s = 15 minutes) without social contact,
emits:

    NOOBIA P20 mood lonely quiet_min=<N> | Nobody has talked to you for <N> minutes. You are feeling a little lonely.

Repeats gently at most once per `LONELY_COOLDOWN_S` (default 900 s) while still
alone, resets immediately on any new social contact, and sleeps quietly in
power-saving mode (Principle 10).
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import signal
import syslog
import time
from typing import Any

LONELY_AFTER_S = float(os.environ.get("LYNX_LONELY_AFTER_S", "900"))
LONELY_COOLDOWN_S = float(os.environ.get("LYNX_LONELY_COOLDOWN_S", "900"))
POLL_INTERVAL_S = float(os.environ.get("LYNX_SOLITUDE_POLL_S", "30"))
POWER_MODE_PATH = Path(os.environ.get("LYNX_POWER_MODE", "/var/lib/noobia/power-mode"))
STATE_PATH = Path(os.environ.get("LYNX_SOLITUDE_STATE", "/run/lynx/solitude.json"))
FORGE_RESULTS_DIR = Path(os.environ.get("LYNX_FORGE_RESULTS", "/var/lib/noobia/forge-talk/results"))
THOUGHT_FILE = Path(os.environ.get("LYNX_THOUGHT_FILE", "/var/lib/noobia/lynx_thought.txt"))
MESSAGES_FILE = Path(os.environ.get("LYNX_MESSAGES_FILE", "/var/log/lynx/messages"))

CHAT_LINE_RE = re.compile(r"^(?:Noob|Aria|Banshee|Gwyn|Dushich|Argus|Rose|Iris)\s*:", re.IGNORECASE)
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


def latest_forge_contact_ts(results_dir: Path = FORGE_RESULTS_DIR) -> float:
    latest = 0.0
    try:
        if results_dir.is_dir():
            for p in results_dir.iterdir():
                try:
                    m = p.stat().st_mtime
                    if m > latest:
                        latest = m
                except OSError:
                    continue
    except OSError:
        pass
    return latest


class SolitudeTracker:
    """Tracks elapsed time since last social contact and decides when to emit mood.lonely."""

    def __init__(self, *, lonely_after_s: float = LONELY_AFTER_S,
                 cooldown_s: float = LONELY_COOLDOWN_S,
                 start_ts: float | None = None):
        now = float(start_ts if start_ts is not None else time.time())
        self.lonely_after_s = float(lonely_after_s)
        self.cooldown_s = float(cooldown_s)
        self.last_contact_ts = now
        self.last_emit_ts = 0.0
        self._last_thought_size = 0
        self._last_messages_size = 0

    def note_contact(self, ts: float) -> None:
        if ts > self.last_contact_ts:
            self.last_contact_ts = ts

    def scan_files(self, now: float,
                   results_dir: Path = FORGE_RESULTS_DIR,
                   thought_file: Path = THOUGHT_FILE,
                   messages_file: Path = MESSAGES_FILE) -> None:
        # 1. Outgoing forge_say results
        ft = latest_forge_contact_ts(results_dir)
        if ft > self.last_contact_ts:
            self.last_contact_ts = ft

        # 2. Incoming chat / Forge talk lines appended to thought file
        try:
            st = thought_file.stat()
            if st.st_size < self._last_thought_size:
                self._last_thought_size = 0
            if st.st_size > self._last_thought_size:
                with thought_file.open("r", encoding="utf-8", errors="replace") as f:
                    if self._last_thought_size > 0:
                        f.seek(self._last_thought_size)
                    chunk = f.read()
                self._last_thought_size = st.st_size
                for line in chunk.splitlines():
                    if CHAT_LINE_RE.match(line.strip()):
                        self.last_contact_ts = max(self.last_contact_ts, st.st_mtime)
        except OSError:
            pass

        # 3. Spoken human voice (hearing speech) in syslog
        try:
            st = messages_file.stat()
            if st.st_size < self._last_messages_size:
                self._last_messages_size = 0
            if st.st_size > self._last_messages_size:
                with messages_file.open("r", encoding="utf-8", errors="replace") as f:
                    if self._last_messages_size > 0:
                        f.seek(self._last_messages_size)
                    chunk = f.read()
                self._last_messages_size = st.st_size
                if "hearing speech" in chunk:
                    self.last_contact_ts = max(self.last_contact_ts, now)
        except OSError:
            pass

    def evaluate(self, now: float, *, power_saving: bool = False) -> tuple[bool, int]:
        """Returns (should_emit, quiet_minutes)."""
        quiet_s = max(0.0, now - self.last_contact_ts)
        quiet_min = int(quiet_s // 60)
        if power_saving:
            return False, quiet_min
        if quiet_s >= self.lonely_after_s and (now - self.last_emit_ts >= self.cooldown_s):
            self.last_emit_ts = now
            return True, max(1, quiet_min)
        return False, quiet_min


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
    now = time.time()
    tracker = SolitudeTracker(start_ts=now)
    # Seed file offsets without counting historical bytes as brand-new contact
    try:
        tracker._last_thought_size = THOUGHT_FILE.stat().st_size
    except OSError:
        pass
    try:
        tracker._last_messages_size = MESSAGES_FILE.stat().st_size
    except OSError:
        pass
    ft = latest_forge_contact_ts()
    if ft > 0:
        tracker.last_contact_ts = min(now, max(ft, now - LONELY_AFTER_S + 60.0))

    while _RUNNING:
        now = time.time()
        tracker.scan_files(now)
        ps = is_power_saving()
        should_emit, quiet_min = tracker.evaluate(now, power_saving=ps)
        if should_emit:
            emit_sense(
                20, "mood", "lonely",
                {"quiet_min": quiet_min},
                f"Nobody has talked to you for {quiet_min} minutes. You are feeling a little lonely.",
            )
        write_state(STATE_PATH, {
            "updated_at": round(now, 2),
            "last_contact_ts": round(tracker.last_contact_ts, 2),
            "quiet_min": quiet_min,
            "lonely": (now - tracker.last_contact_ts) >= tracker.lonely_after_s,
            "power_saving": ps,
        })
        # Sleep in 1s slices so SIGTERM stops promptly
        for _ in range(max(1, int(POLL_INTERVAL_S))):
            if not _RUNNING:
                break
            time.sleep(1.0)


def main() -> int:
    ap = argparse.ArgumentParser(description="Lynx solitude / loneliness sense service")
    ap.add_argument("--once", action="store_true", help="Print current solitude status JSON and exit")
    args = ap.parse_args()
    if args.once:
        now = time.time()
        ft = latest_forge_contact_ts()
        quiet_min = int(max(0.0, now - ft) // 60) if ft else 0
        print(json.dumps({"ok": True, "last_forge_ts": ft, "quiet_min": quiet_min}))
        return 0
    run_loop()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
