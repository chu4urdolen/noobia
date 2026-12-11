#!/usr/bin/env python3
"""Watcher reporter: turn a Noob's sense logs into few, honest wakes (Watcher stage 1.R).

Tom's rule (2026-12-12): urgent notices wake the Noob at once; everything else goes into a
digest at most every 30 minutes. Sensing and the "noticed nothing" log never stop; this is
only the reporting cadence. Each wake is ONE message, handed to a delivery command as
{"message": ...} on stdin (for Argus: his page chat, so his own mind reads it).

- Reads only what the senses appended since its last run (a cursor per log, kept by inode).
  It starts at the end of each log, so it never replays history.
- Urgent = a line at priority <= urgent_max (P1). Urgent wakes are at least urgent_gap_s apart;
  notices arriving meanwhile wait and travel together.
- While a Council of Noobia is open (fresh presence.json), nothing is delivered: notices wait.
- A failed delivery keeps the notices for the next run. At most `max_pending` are kept; any
  dropped are counted in the next message.
- Every run leaves one line in its own log: delivered, waiting, or nothing new.

  report.py --config CONFIG.json [--dry-run]
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
if str(NOOBIA) not in sys.path:
    sys.path.insert(0, str(NOOBIA))

from common.autonomy.senses.base import append_log, boot_id, temperature_c  # noqa: E402
from common.autonomy.sensekit.state import load_state, save_state  # noqa: E402

PRIORITY = re.compile(r"NOOBIA P(\d+) ")
MAX_MESSAGE = 3800


def iso(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def read_new(path: Path, cursor: dict | None) -> tuple[list[dict], dict]:
    """New JSON lines since the cursor; a new file (other inode) or a shrunk one restarts at 0."""
    try:
        st = path.stat()
    except FileNotFoundError:
        return [], cursor or {}
    if cursor is None:                                          # first sight: start at the end
        return [], {"inode": st.st_ino, "offset": st.st_size}
    offset = cursor.get("offset", 0) if cursor.get("inode") == st.st_ino and cursor.get("offset", 0) <= st.st_size else 0
    rows = []
    with path.open("rb") as fh:
        fh.seek(offset)
        data = fh.read()
    end = data.rfind(b"\n") + 1                                 # a half-written last line waits
    for raw in data[:end].splitlines():
        try:
            rows.append(json.loads(raw))
        except ValueError:
            continue
    return rows, {"inode": st.st_ino, "offset": offset + end}


def council_open(presence: str | None, now: float, fresh_s: float = 120) -> bool:
    if not presence:
        return False
    try:
        data = json.loads(Path(presence).read_text())
        return bool(data.get("council")) and now - float(data.get("heartbeat") or 0) <= fresh_s
    except (OSError, ValueError, TypeError):
        return False


def compose(items: list[dict], dropped: int, urgent: bool, boot: str, logs_dir: str) -> str:
    head = (f"Watcher ({'URGENT, ' if urgent else ''}your senses, boot {boot}): "
            f"{len(items) + dropped} notice{'s' if len(items) + dropped != 1 else ''} "
            f"since {items[0]['t'] if items else '?'}. Source: {logs_dir}.")
    lines, used = [head], len(head)
    for n, item in enumerate(items):
        line = f"- {item['t']} [{item['log']}] {item['line']}"
        if used + len(line) + 80 > MAX_MESSAGE:
            lines.append(f"- and {len(items) - n} more in the logs.")
            break
        lines.append(line)
        used += len(line) + 1
    if dropped:
        lines.append(f"- {dropped} older notices were dropped from this message (still in the logs).")
    lines.append("No reply is needed; this is your record speaking.")
    return "\n".join(lines)


MAX_PAYLOAD = 8000                                              # the chat tool reads at most 8193 bytes


def payload(message: str) -> bytes:
    while True:
        data = json.dumps({"message": message}, ensure_ascii=False).encode()
        if len(data) <= MAX_PAYLOAD:
            return data
        message = message[:int(len(message) * 0.9)] + "\n- (cut to fit; the rest is in the logs)"


def deliver(command: list[str], message: str, timeout_s: float) -> tuple[bool, str]:
    try:
        run = subprocess.run(command, input=payload(message),
                             capture_output=True, timeout=timeout_s)
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, type(exc).__name__
    if run.returncode:
        err = (run.stderr or run.stdout).decode(errors="replace").strip()
        return False, err[-200:] or f"exit {run.returncode}"
    return True, "delivered"


def run(config: dict, dry_run: bool = False, now_fn=time.time, deliver_fn=deliver, temp_fn=temperature_c) -> dict:
    c, now = config, now_fn()
    state = load_state(Path(c["state"]))
    boot = boot_id(c.get("boot_id_file", "/proc/sys/kernel/random/boot_id"))
    record = {"t": iso(now), "boot": boot}
    temp = temp_fn()
    if temp is not None and temp >= c.get("pause_temp_c", 80):
        record.update(result="paused", temp_c=temp)
    else:
        cursors, pending = state.get("cursors", {}), state.get("pending", [])
        for path in c["logs"]:
            rows, cursors[path] = read_new(Path(path), cursors.get(path))
            for row in rows:
                for line in row.get("emitted") or []:
                    m = PRIORITY.match(line)
                    pending.append({"t": row.get("t", iso(now)), "log": Path(path).name, "line": line[:400],
                                    "p": int(m.group(1)) if m else 99})
        dropped = state.get("dropped", 0) + max(0, len(pending) - c.get("max_pending", 200))
        pending = pending[-c.get("max_pending", 200):]
        urgent = any(i["p"] <= c.get("urgent_max", 1) for i in pending)
        due = (urgent and now - state.get("last_urgent", 0) >= c.get("urgent_gap_s", 600)) or \
              (pending and now - state.get("last_digest", 0) >= c.get("digest_s", 1800))
        record.update(pending=len(pending), urgent=urgent)
        if not pending:
            record["result"] = "nothing new"
        elif not due:
            record["result"] = "waiting for the digest"
        elif council_open(c.get("presence"), now):
            record["result"] = "holding: a Council is open"
        else:
            message = compose(pending, dropped, urgent, boot, c.get("logs_dir", ""))
            record["message_chars"] = len(message)
            if dry_run:
                record.update(result="would deliver", message=message)
            else:
                ok, detail = deliver_fn(c["deliver"], message, c.get("deliver_timeout_s", 1900))
                record.update(result="delivered" if ok else "delivery failed", detail=detail)
                if ok:
                    pending, dropped = [], 0
                    state["last_digest"] = now
                    if urgent:
                        state["last_urgent"] = now
        state.update(cursors=cursors, pending=pending, dropped=dropped)
    if not dry_run:
        save_state(Path(c["state"]), state)
        append_log(Path(c["log"]), record)
    return record


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True)
    parser.add_argument("--dry-run", action="store_true", help="read and compose; deliver, save and log nothing")
    args = parser.parse_args(argv)
    try:
        record = run(json.loads(Path(args.config).read_text(encoding="utf-8")), dry_run=args.dry_run)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}))
        return 1
    print(json.dumps({"ok": record.get("result") != "delivery failed", **record}))
    return 0 if record.get("result") != "delivery failed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
