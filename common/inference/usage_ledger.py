#!/usr/bin/env python3
"""Token ledger for Nexus inference: who used how many tokens, per UTC day.

The inference proxy records one row per generation request it forwards (client address, path,
model, input and output tokens, seconds). Scope: generation only (responses, chat, generate);
/v1/embeddings calls are not counted, on purpose: the question is what thoughts cost. Tom (2026-12-04) wants Lynx's real token use measured
before choosing her inference chain: Nexus GPU first (10 s to first token), then OpenAI's free
data-sharing tokens while they last (counted per UTC day), then DeepSeek.

Usage:  inference-usage [--days N] [--json]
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

DB = Path(os.environ.get("NOOBIA", "/noobia")) / "common" / "inference" / "state" / "usage.sqlite3"
TAIL = 65536  # usage sits at the end of a reply or in the last stream event
NAMES = {"192.168.100.107": "Lynx", "10.77.241.2": "Lynx", "192.168.100.105": "Argus", "127.0.0.1": "Nexus"}
_PAIRS = (("input_tokens", "output_tokens"), ("prompt_tokens", "completion_tokens"),
          ("prompt_eval_count", "eval_count"))


def tokens(tail: bytes) -> tuple[int, int] | None:
    """Last (input, output) token counts found in the end of a reply, streamed or not."""
    text = tail.decode("utf-8", "ignore")
    for a, b in _PAIRS:
        ins = re.findall(rf'"{a}"\s*:\s*(\d+)', text)
        outs = re.findall(rf'"{b}"\s*:\s*(\d+)', text)
        if ins and outs:
            return int(ins[-1]), int(outs[-1])
    return None


def connect(db: Path = DB) -> sqlite3.Connection:
    db.parent.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(db, timeout=5)
    conn.execute("CREATE TABLE IF NOT EXISTS usage (t REAL, client TEXT, path TEXT, model TEXT,"
                 " status INTEGER, tin INTEGER, tout INTEGER, seconds REAL)")
    return conn


def record(client: str, path: str, model: str, status: int, tail: bytes, seconds: float,
           db: Path = DB) -> None:
    """Never raises: a ledger problem must not disturb inference."""
    try:
        pair = tokens(tail) or (None, None)
        conn = connect(db)
        try:
            with conn:
                conn.execute("INSERT INTO usage VALUES (?,?,?,?,?,?,?,?)",
                             (time.time(), client, path, model, status, pair[0], pair[1], round(seconds, 2)))
        finally:
            conn.close()
    except Exception as exc:  # noqa: BLE001
        print(f"usage ledger: {type(exc).__name__}: {exc}", file=sys.stderr)


def summary(days: int = 2, db: Path = DB) -> list[dict]:
    conn = connect(db)
    try:
        rows = conn.execute(
            "SELECT date(t,'unixepoch') d, client, COUNT(*), SUM(COALESCE(tin,0)), SUM(COALESCE(tout,0)),"
            " SUM(tin IS NULL), MAX(seconds) FROM usage WHERE t >= ? GROUP BY d, client ORDER BY d, client",
            (time.time() - days * 86400,)).fetchall()
    finally:
        conn.close()
    return [{"day_utc": d, "client": NAMES.get(c, c), "calls": n, "input_tokens": i, "output_tokens": o,
             "uncounted_calls": u, "longest_s": m} for d, c, n, i, o, u, m in rows]


def main() -> int:
    ap = argparse.ArgumentParser(description="Nexus inference tokens per UTC day and client")
    ap.add_argument("--days", type=int, default=2)
    ap.add_argument("--json", action="store_true")
    a = ap.parse_args()
    rows = summary(a.days)
    if a.json:
        print(json.dumps(rows))
    elif not rows:
        print("no inference recorded yet")
    else:
        for r in rows:
            print(f"{r['day_utc']}  {r['client']:<16} {r['calls']:>5} calls  "
                  f"{r['input_tokens']:>11,} in  {r['output_tokens']:>9,} out  "
                  f"(uncounted {r['uncounted_calls']}, longest {r['longest_s']} s)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
