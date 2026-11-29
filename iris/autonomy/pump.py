#!/usr/bin/env python3
"""Move Iris relay observations into her durable agent queue without a cursor gap."""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import fcntl
import os
from pathlib import Path
import sqlite3
import sys
import time

ROOT = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path.insert(0, str(ROOT / "common/autonomy"))
sys.path.insert(0, str(ROOT / "iris/autonomy"))

from agent_link import make_message  # noqa: E402
from ranker import Ranker  # noqa: E402
from sense import parse_line  # noqa: E402
from iris_adapter import IrisAdapter  # noqa: E402
from normalize import sense_line  # noqa: E402

DB = ROOT / "iris/private/senses.sqlite3"
STATE = ROOT / "iris/private/autonomy"
PATTERNS = ROOT / "iris/autonomy/patterns.json"


def pump(db_path=DB, state_dir=STATE, patterns=PATTERNS, limit=100):
    state_dir = Path(state_dir)
    state_dir.mkdir(parents=True, exist_ok=True)
    with (state_dir / "pump.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        adapter = IrisAdapter(state_dir / "adapter",
                              kill_switch=state_dir / "disable",
                              log=lambda line: print(line, flush=True))
        ranker = Ranker.load_patterns(patterns)
        db = sqlite3.connect(db_path, timeout=10)
        try:
            db.execute("PRAGMA busy_timeout=10000")
            db.execute("CREATE TABLE IF NOT EXISTS processing "
                       "(id TEXT PRIMARY KEY, state TEXT NOT NULL, message_id TEXT, "
                       "handled_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
            db.commit()
            rows = db.execute("SELECT rowid, id, utc, source, kind, raw FROM events "
                              "WHERE delivered=0 ORDER BY rowid LIMIT ?", (limit,)).fetchall()
            handled = queued = ignored = 0
            suppressed = set()
            for rowid, event_id, utc, source, kind, raw in rows:
                if event_id in suppressed:
                    continue
                if source == "neo.usb" and kind == "LINK_DOWN":
                    next_link = db.execute("SELECT id,utc,kind FROM events "
                                           "WHERE rowid>? AND source='neo.usb' "
                                           "ORDER BY rowid LIMIT 1", (rowid,)).fetchone()
                    observed_at = datetime.strptime(utc, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                    if next_link and next_link[2] == "LINK_UP":
                        up_at = datetime.strptime(next_link[1], "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
                        if 0 <= (up_at - observed_at).total_seconds() <= 10:
                            with db:
                                db.executemany("INSERT OR REPLACE INTO processing(id,state) VALUES(?,?)",
                                               [(event_id, "transient_link"), (next_link[0], "transient_link")])
                                db.executemany("UPDATE events SET delivered=1 WHERE id=?",
                                               [(event_id,), (next_link[0],)])
                            suppressed.add(next_link[0])
                            handled += 2
                            ignored += 2
                            continue
                    if not next_link and (datetime.now(timezone.utc) - observed_at).total_seconds() < 10:
                        break  # wait briefly before presenting a possibly transient loss
                line = sense_line({"id": event_id, "utc": utc, "source": source,
                                   "kind": kind, "raw": raw})
                parsed = parse_line(line)
                if parsed is None:
                    raise ValueError(f"invalid sense line for {event_id}")
                result = ranker.process([parsed], time.monotonic())
                deliveries = result.get("deliveries") or []
                if ranker.is_ignored(parsed) or (result["explained"] and not deliveries):
                    outcome, message_id = "ignored", None
                else:
                    text = deliveries[0][0] if deliveries else "Unmatched observation: " + line
                    text = text.replace("\n", " ")[:500]
                    message = make_message("iris", "ranker", "observation", text,
                                           evidence=[line[:450]],
                                           pattern_id=deliveries[0][1] if deliveries else None,
                                           event_ids=[event_id])
                    message["id"] = event_id.removeprefix("iris-")
                    receipt = adapter.deliver(message)
                    if receipt["status"] not in ("delivered", "duplicate"):
                        break  # keep this and later observations pending
                    outcome, message_id = "queued", message["id"]
                with db:
                    db.execute("INSERT OR REPLACE INTO processing(id,state,message_id) "
                               "VALUES(?,?,?)", (event_id, outcome, message_id))
                    db.execute("UPDATE events SET delivered=1 WHERE id=?", (event_id,))
                handled += 1
                queued += outcome == "queued"
                ignored += outcome == "ignored"
            return {"handled": handled, "queued": queued, "ignored": ignored,
                    "pending": db.execute("SELECT count(*) FROM events WHERE delivered=0").fetchone()[0]}
        finally:
            db.close()


if __name__ == "__main__":
    import json
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--limit", type=int, default=100)
    args = parser.parse_args()
    print(json.dumps(pump(limit=max(1, min(args.limit, 1000)))))
