#!/usr/bin/env python3
"""Inference ledger for Ada (Nexus RTX 5090): seconds on Ada and tokens written, per UTC day, Noob, and kind of work.

The inference proxy records one row per generation request on both port 8080 (LAN Noobs: Lynx,
Argus, Iris) and port 11435 (Dushich: solo, helper ask/mirror/task/explore/summarize, Aigel).
Scope: generation only (responses, chat, generate); /v1/embeddings calls are not counted.

Note: `seconds` measures active time on Ada (excluding time spent waiting in the queue).
Prompt/input tokens (`in`) are largely KV-cached on Ada, so `seconds` on Ada and tokens
written (`out`) show where real GPU time goes (Gwyn & Rose, 2026-12-21).

Usage:  inference-usage [--days N] [--by-kind] [--json]
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import time

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
DB = NOOBIA / "common" / "inference" / "state" / "usage.sqlite3"
TAIL = 65536  # usage sits at the end of a reply or in the last stream event
NAMES = {
    "192.168.100.107": "Lynx",
    "10.77.241.2": "Lynx",
    "192.168.100.105": "Argus",
    "192.168.100.153": "Iris",
    "192.168.100.154": "Iris",
    "127.0.0.1": "Nexus",
}
_PAIRS = (("input_tokens", "output_tokens"), ("prompt_tokens", "completion_tokens"),
          ("prompt_eval_count", "eval_count"))
_CONTACTS_CACHE: dict[str, object] = {"at": 0.0, "ips": {}}


def _contact_ips(max_age_s: float = 60.0) -> dict[str, str]:
    now = time.monotonic()
    if now - float(_CONTACTS_CACHE["at"]) < max_age_s:
        return dict(_CONTACTS_CACHE["ips"])  # type: ignore[arg-type]
    ips: dict[str, str] = {}
    try:
        autonomy_dir = str(NOOBIA / "common" / "autonomy")
        if autonomy_dir not in sys.path:
            sys.path.insert(0, autonomy_dir)
        import contacts  # noqa: PLC0415
        for entry in contacts.read().get("inhabitants", []):
            ip = entry.get("ip")
            name = entry.get("name")
            if ip and name and ip not in ips:
                ips[ip] = name
    except Exception:  # noqa: BLE001
        pass
    _CONTACTS_CACHE.update({"at": now, "ips": ips})
    return ips


def client_name(raw_client: str) -> str:
    """Resolve an IP address to a Noob name via NAMES + contact book; pass named clients through."""
    if raw_client in NAMES:
        return NAMES[raw_client]
    return _contact_ips().get(raw_client, raw_client)


def _find_loopback_inode(client_port: int, server_port: int, proc: str = "/proc") -> str | None:
    """Find the socket inode for a loopback TCP client_port -> server_port connection."""
    c_hex = f"{client_port:04X}"
    s_hex = f"{server_port:04X}"
    v4_local = f"0100007F:{c_hex}"
    v4_remote = f"0100007F:{s_hex}"
    v6_locals = {f"00000000000000000000000001000000:{c_hex}", f"0000000000000000FFFF00000100007F:{c_hex}"}
    v6_remotes = {f"00000000000000000000000001000000:{s_hex}", f"0000000000000000FFFF00000100007F:{s_hex}"}
    for fname, is_v6 in (("net/tcp", False), ("net/tcp6", True)):
        path = Path(proc) / fname
        if not path.is_file():
            continue
        try:
            lines = path.read_text(encoding="ascii", errors="ignore").splitlines()[1:]
        except OSError:
            continue
        for line in lines:
            parts = line.split()
            if len(parts) < 10:
                continue
            loc, rem, inode = parts[1].upper(), parts[2].upper(), parts[9]
            if not is_v6 and loc == v4_local and rem == v4_remote:
                return inode
            if is_v6 and loc in v6_locals and rem in v6_remotes:
                return inode
    return None


def _pid_for_inode(inode: str, proc: str = "/proc") -> int | None:
    target = f"socket:[{inode}]"
    try:
        entries = list(os.scandir(proc))
    except OSError:
        return None
    for entry in entries:
        if not entry.name.isdigit():
            continue
        fd_dir = f"{entry.path}/fd"
        try:
            for fd in os.scandir(fd_dir):
                try:
                    if os.readlink(fd.path) == target:
                        return int(entry.name)
                except OSError:
                    continue
        except OSError:
            continue
    return None


def map_local_attribution(agent: str, kind: str) -> tuple[str, str]:
    """Map dushich-status (agent, kind) to (client, kind) for the usage ledger."""
    agent = (agent or "").strip().lower()
    kind = (kind or "").strip().lower()
    if agent == "aigel" or kind == "aigel":
        return "Aigel", "aigel"
    if agent == "dushich":
        return "Dushich", kind or "solo"
    if agent in ("aria", "banshee", "gwyn"):
        return "Dushich", f"{kind or 'ask'}:{agent}"
    return "Dushich", kind or "local"


def classify_local_port(client_port: int, server_port: int = 11435, proc: str = "/proc") -> tuple[str, str]:
    """Identify which local Noob/kind opened loopback client_port -> server_port. Never raises."""
    try:
        inode = _find_loopback_inode(client_port, server_port, proc=proc)
        if not inode:
            return "Dushich", "local"
        pid = _pid_for_inode(inode, proc=proc)
        if not pid:
            return "Dushich", "local"
        dushich_dir = str(NOOBIA / "common" / "dushich")
        if dushich_dir not in sys.path:
            sys.path.insert(0, dushich_dir)
        import status as dstatus  # noqa: PLC0415
        procs = dstatus.read_processes(proc=proc)
        clis = dstatus.agent_clis(procs)
        agent, kind = dstatus.attribute(pid, procs, clis)
        return map_local_attribution(agent, kind)
    except Exception:  # noqa: BLE001
        return "Dushich", "local"


def tokens(tail: bytes) -> tuple[int, int] | None:
    """Last (input, output) token counts found in the end of a reply, streamed or not."""
    text = tail.decode("utf-8", "ignore")
    for a, b in _PAIRS:
        ins = re.findall(rf'"{a}"\s*:\s*(\d+)', text)
        outs = re.findall(rf'"{b}"\s*:\s*(\d+)', text)
        if ins and outs:
            return int(ins[-1]), int(outs[-1])
    return None


def connect(db: Path = DB, migrate: bool = False) -> sqlite3.Connection:
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db, timeout=5)
    if migrate:
        conn.execute("CREATE TABLE IF NOT EXISTS usage (t REAL, client TEXT, path TEXT, model TEXT,"
                     " status INTEGER, tin INTEGER, tout INTEGER, seconds REAL, kind TEXT NOT NULL DEFAULT '')")
        cols = {r[1] for r in conn.execute("PRAGMA table_info(usage)").fetchall()}
        if "kind" not in cols:
            conn.execute("ALTER TABLE usage ADD COLUMN kind TEXT NOT NULL DEFAULT ''")
    return conn


def record(client: str, path: str, model: str, status: int, tail: bytes, seconds: float,
           db: Path = DB, kind: str = "") -> None:
    """Never raises: a ledger problem must not disturb inference."""
    try:
        pair = tokens(tail) or (None, None)
        conn = connect(db, migrate=True)
        try:
            with conn:
                conn.execute(
                    "INSERT INTO usage(t, client, path, model, status, tin, tout, seconds, kind)"
                    " VALUES (?,?,?,?,?,?,?,?,?)",
                    (time.time(), client, path, model, status, pair[0], pair[1], round(seconds, 2), kind or ""),
                )
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"usage ledger: {type(exc).__name__}: {exc}", file=sys.stderr)


def summary(days: int = 2, by_kind: bool = False, db: Path = DB) -> list[dict]:
    if not db.exists():
        return []
    conn = connect(db, migrate=False)
    try:
        cols = {r[1] for r in conn.execute("PRAGMA table_info(usage)").fetchall()}
        if not cols:
            return []
        kind_expr = "COALESCE(kind,'')" if "kind" in cols else "''"
        rows = conn.execute(
            f"SELECT date(t,'unixepoch') d, client, {kind_expr}, COUNT(*),"
            " SUM(COALESCE(seconds,0)), SUM(COALESCE(tin,0)), SUM(COALESCE(tout,0)),"
            " SUM(tout IS NULL), MAX(COALESCE(seconds,0))"
            f" FROM usage WHERE t >= ? GROUP BY d, client, {kind_expr}",
            (time.time() - days * 86400,),
        ).fetchall()
    finally:
        conn.close()

    merged: dict[tuple[str, ...], dict] = {}
    for d, raw_client, raw_kind, calls, secs, tin, tout, uncounted, longest in rows:
        name = client_name(raw_client)
        kind = raw_kind or "lan"
        key = (d, name, kind) if by_kind else (d, name)
        slot = merged.get(key)
        if slot is None:
            slot = {
                "day_utc": d,
                "client": name,
                "calls": 0,
                "seconds": 0.0,
                "output_tokens": 0,
                "input_tokens": 0,
                "uncounted_calls": 0,
                "longest_s": 0.0,
            }
            if by_kind:
                slot["kind"] = kind
            merged[key] = slot
        slot["calls"] += int(calls)
        slot["seconds"] = round(slot["seconds"] + float(secs), 1)
        slot["output_tokens"] += int(tout)
        slot["input_tokens"] += int(tin)
        slot["uncounted_calls"] += int(uncounted)
        slot["longest_s"] = round(max(slot["longest_s"], float(longest)), 2)

    out = list(merged.values())
    for r in out:
        r["avg_s"] = round(r["seconds"] / r["calls"], 1) if r["calls"] else 0.0
    out.sort(key=lambda r: (r["day_utc"], -r["seconds"], r["client"], r.get("kind", "")))
    return out


def _fmt_dur(secs: float) -> str:
    if secs >= 3600:
        return f"{secs / 3600:.1f}h"
    if secs >= 60:
        return f"{secs / 60:.1f}m"
    return f"{secs:.0f}s"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Ada (Nexus GPU) active inference seconds (excluding queue wait) and tokens per UTC day, Noob, and kind"
    )
    ap.add_argument("--days", type=int, default=2)
    ap.add_argument("--by-kind", action="store_true", help="Break each Noob down by kind of work")
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args(argv)
    rows = summary(a.days, by_kind=a.by_kind)
    if a.json:
        print(json.dumps(rows))
    elif not rows:
        print("no inference recorded yet")
    else:
        for r in rows:
            label = f"{r['client']} ({r['kind']})" if a.by_kind else r["client"]
            print(
                f"{r['day_utc']}  {label:<24} {r['seconds']:>8.1f}s ({_fmt_dur(r['seconds']):>5})  "
                f"{r['output_tokens']:>9,} out  {r['calls']:>5} calls  "
                f"(avg {r['avg_s']:>5.1f}s, max {r['longest_s']:>6.1f}s, {r['input_tokens']:,} in*, uncounted {r['uncounted_calls']})"
            )
        print("* `in` tokens are largely KV-cached on Ada; `seconds` and `out` (tokens written) show real GPU time.")
    return 0


if __name__ == "__main__":
    sys.exit(main())
