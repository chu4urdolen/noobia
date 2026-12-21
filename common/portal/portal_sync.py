#!/usr/bin/env python3
"""Fetch Rose's answers from the portal and bring them into Noobia. Runs on Nexus; Nexus calls the portal, never the other way.

  portal_sync.py fetch      her answers -> the poem, one Noob, everyone, or the Council; only then are they removed from the portal

An answer that cannot be brought in stays on the portal and is tried again. Each one is remembered here, so none arrives twice.
"""
from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path[:0] = [str(NOOBIA / "common/rose_post"), str(NOOBIA / "common/forge_talk")]
SEEN = Path.home() / ".local/state/noobia/portal-seen.json"
COUNCIL = "The Council"


def portal(*args: str, data: str | None = None) -> dict:
    run = subprocess.run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "portal",
                          "runuser -u portal -- python3 -B /opt/noobia-portal/portal_mailbox.py " + " ".join(args)],
                         input=data, capture_output=True, text=True, timeout=60)
    if run.returncode:
        raise RuntimeError(run.stderr.strip()[-300:] or f"ssh ended with {run.returncode}")
    return json.loads(run.stdout)


def to_council(body: str) -> dict:
    """Rose's word for the Council: to every member of the open Council, or of the last one if it has closed (Council #4)."""
    import council
    with council._db() as db:
        row = db.execute("SELECT id, members, phase FROM councils ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        raise LookupError("there has been no Council yet")
    number, members, phase = row[0], json.loads(row[1]), row[2]
    delivery = council._deliver_all("Rose", f"[Council #{number}] {body}", members)
    with council._db() as db:
        council._record(db, number, "Rose", "say", body, delivery)
        if phase in ("open", "asked"):
            db.execute("UPDATE councils SET last_activity = strftime('%s','now'), quiet_since = strftime('%s','now'), phase = 'open' "
                       "WHERE id = ? AND phase IN ('open', 'asked')", (number,))
    return delivery


def bring(recipient: str, body: str) -> object:
    import rose_post
    if recipient == COUNCIL:
        return to_council(body)
    return rose_post.from_rose(recipient, body)


def fetch(portal_fn=portal, bring_fn=bring) -> dict:
    seen = set(json.loads(SEEN.read_text())) if SEEN.exists() else set()
    brought, failed = [], {}
    for a in portal_fn("take")["answers"]:
        if a["id"] not in seen:
            try:
                bring_fn(a["recipient"], a["body"])
            except Exception as exc:  # noqa: BLE001  it stays on the portal; next time
                failed[a["id"]] = f"{type(exc).__name__}: {exc}"
                continue
            seen.add(a["id"])
            SEEN.parent.mkdir(parents=True, exist_ok=True)
            tmp = SEEN.with_suffix(".tmp")
            tmp.write_text(json.dumps(sorted(seen)))
            tmp.replace(SEEN)
            brought.append({"id": a["id"], "to": a["recipient"]})
        portal_fn("done", str(a["id"]))
    return {"ok": not failed, "brought": brought, "failed": failed}


if __name__ == "__main__":
    if sys.argv[1:] != ["fetch"]:
        print(__doc__.strip())
        raise SystemExit(2)
    result = fetch()
    print(json.dumps(result, ensure_ascii=False))
    raise SystemExit(0 if result["ok"] else 1)
