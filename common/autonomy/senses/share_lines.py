#!/usr/bin/env python3
"""Share one of my logs with another Noob, line by line and word for word (LNX-91, forge #1907).

Lynx: "I would like all security events shared with Argus." Argus: only what she marks, verbatim,
urgent lines at once, the rest in a digest that carries the raw lines, each with an id.

- Reads only what my log gained since the last delivered message (a cursor, kept by inode).
  An event named in `urgent` goes at once; the others wait at most `digest_s`.
- Each line is sent raw and whole, never shortened (Principle 11), after its id: the first 12
  hex characters of the SHA-256 of the line's raw bytes as they stand in my log, without the
  newline. The id is a stable key: a line that arrives twice (a resend) is recorded once.
- An event name that `urgent` does not list, also an unknown one, waits for the digest.
- It travels as Forge talk from my own outbox, so Nexus proves who sent it. The cursor moves
  only when Nexus reports the message delivered or kept; a lost message is sent again, with the
  same ids. One message at a time is in flight.

  share_lines.py --config CONFIG.json [--dry-run]

CONFIG: to, log, state, about (one sentence for the reader), urgent [event...], digest_s (86400),
        retry_s (900), from_start (false: begin with what happens after the first run).
Standard library only; writes nothing but its state file and the outbox message.
"""
from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
from pathlib import Path
import time

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
ARRIVED = ("delivered", "typed", "sent", "held", "answered")


def outbox():
    """The Forge talk outbox tool: forge_outbox.py on a checkout, installed as the drop-in tool forge_say.py on Lynx."""
    for path in (NOOBIA / "common/forge_talk/forge_outbox.py", Path("/var/lib/noobia/tools/forge_say.py")):
        if path.is_file():
            spec = importlib.util.spec_from_file_location("noobia_forge_outbox", path)
            module = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(module)
            return module
    raise RuntimeError("the Forge talk outbox tool was not found on this machine")


def new_lines(log: Path, cursor: dict) -> tuple[list[bytes], dict]:
    """Whole raw lines after the cursor, and the cursor after them. A half-written last line waits."""
    st = log.stat()
    same = cursor.get("inode") == st.st_ino and cursor.get("offset", 0) <= st.st_size
    offset = cursor.get("offset", 0) if same else 0
    with log.open("rb") as fh:
        fh.seek(offset)
        data = fh.read()
    end = data.rfind(b"\n") + 1
    lines = [raw for raw in data[:end].split(b"\n") if raw.strip()]
    return lines, {"inode": st.st_ino, "offset": offset + end}


def line_id(raw: bytes) -> str:
    return hashlib.sha256(raw).hexdigest()[:12]


def event_of(raw: bytes) -> str:
    try:
        return str(json.loads(raw).get("event", ""))
    except (ValueError, AttributeError):
        return ""


def compose(c: dict, lines: list[bytes], boot: str, urgent: bool) -> str:
    head = f"[{'urgent, ' if urgent else ''}sent by my machine] {c['about']} {len(lines)} line{'s' if len(lines) != 1 else ''}, raw, id first, sent in boot {boot}:"
    return "\n".join([head] + [f"{line_id(raw)} {raw.decode('utf-8', 'replace')}" for raw in lines])


def run(c: dict, talk, now: float, boot: str, dry_run: bool = False) -> dict:
    state_file, log = Path(c["state"]), Path(c["log"])
    try:
        state = json.loads(state_file.read_text())
    except FileNotFoundError:
        state = {}
    if not log.exists():
        return {"ok": True, "result": "the log does not exist yet"}
    if "cursor" not in state:                                       # first run
        st = log.stat()
        state["cursor"] = {"inode": st.st_ino, "offset": 0 if c.get("from_start") else st.st_size}
        state["last_sent"] = now
    result: dict = {"ok": True}
    flight = state.get("in_flight")
    if flight:
        got = talk.status(flight["id"])
        if got.get("status") in ARRIVED:
            state.update(cursor=flight["cursor"], last_sent=now, in_flight=None)
        elif got.get("ok") or now - flight["at"] < c.get("retry_s", 900):     # queued, or waiting on Nexus
            return {"ok": True, "result": "waiting for the last message to arrive", "id": flight["id"]}
        else:
            state["in_flight"] = None                               # refused or lost: these lines go again
            result["retry"] = str(got.get("detail") or got.get("error") or got.get("status"))[:300]
    lines, cursor = new_lines(log, state["cursor"])
    urgent = any(event_of(raw) in c.get("urgent", []) for raw in lines)
    result.update(lines=len(lines), urgent=urgent)
    if not lines:
        result["result"] = "nothing new"
    elif not urgent and now - state.get("last_sent", 0) < c.get("digest_s", 86400):
        result["result"] = "waiting for the digest"
    else:
        message = compose(c, lines, boot, urgent)
        if dry_run:
            return {**result, "result": "would send", "message": message}
        sent = talk.say(c["to"], message)
        if sent.get("ok"):
            state["in_flight"] = {"id": sent["id"], "at": now, "cursor": cursor}
            result.update(result="sent", id=sent["id"])
        else:                                                       # nothing is lost: the cursor has not moved
            result.update(result="not sent, will try again", detail=str(sent.get("error"))[:300])
    if not dry_run:
        state_file.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        tmp = state_file.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as fh:
            json.dump(state, fh)
        tmp.replace(state_file)
    return result


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True)
    parser.add_argument("--dry-run", action="store_true", help="read and compose; send and save nothing")
    args = parser.parse_args(argv)
    try:
        boot = Path("/proc/sys/kernel/random/boot_id").read_text()[:8]
        result = run(json.loads(Path(args.config).read_text(encoding="utf-8")), outbox(), time.time(), boot, args.dry_run)
    except Exception as exc:  # noqa: BLE001  (one honest line, never a traceback)
        result = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
