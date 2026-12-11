"""What every Watcher sense shares: boot id, clock sync, heat, and the one-line-per-run log."""
from __future__ import annotations

from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess

BOOT_ID = "/proc/sys/kernel/random/boot_id"


def boot_id(path: str = BOOT_ID) -> str:
    """The first 8 characters of this boot's id: every line carries it."""
    return Path(path).read_text().strip()[:8]


def clock_synced() -> bool:
    try:
        out = subprocess.run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
                             capture_output=True, text=True, timeout=5).stdout.strip()
        return out == "yes"
    except (OSError, subprocess.TimeoutExpired):
        return Path("/run/systemd/timesync/synchronized").exists()


def temperature_c():
    try:
        return int(Path("/sys/class/thermal/thermal_zone0/temp").read_text()) / 1000
    except (OSError, ValueError):
        return None


def append_log(path: Path, record: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
    with os.fdopen(fd, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(record, sort_keys=True) + "\n")


def log_run(path: str, result: dict, seen: dict) -> None:
    """One line per run, including the runs that noticed nothing (Argus's condition)."""
    emitted = result.get("emitted", [])
    append_log(Path(path), {
        "t": datetime.now(timezone.utc).isoformat(timespec="seconds"),
        "ok": result.get("ok"), "boot": seen.get("boot"), "synced": seen.get("synced"),
        "paused": seen.get("paused", False), "observed": seen, "emitted": emitted,
        "noticed": emitted or "nothing", **({"error": result["error"]} if "error" in result else {}),
    })
