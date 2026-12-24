#!/usr/bin/env python3
"""Live contact book: every inhabitant, whether they answer right now, where, and whether
they can be messaged (Forge talk). The same file runs on Nexus and on a Noob's own machine.

  live_contacts.py show [--json] [--dir DIR]      read the live book (on Nexus: the presence service's)
  live_contacts.py serve --self Lynx --dir DIR    device service: probe from here every 30 s
                                                  (5 min in power saving), merge Nexus's pushed view,
                                                  write DIR/contacts.json

Reachability is probed from the machine the book is built on (TCP to the contact book's
ports, 0.6 s each), so a Noob's own copy still says who answers when Nexus is away.
Conversation state (can they be messaged now) comes from Nexus's forge-presence service,
which sees the Forge terminals and pushes its view to Lynx and Argus every 20 s.
Standard library plus contacts.py (the shared contact-book parser); never sends anything.
"""

from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import json
import os
from pathlib import Path
import signal
import socket
import sys
import time

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
for _p in (Path(__file__).resolve().parent, NOOBIA / "common/autonomy", Path("/usr/local/lib/noobia/autonomy")):
    if (_p / "contacts.py").is_file() and str(_p) not in sys.path:
        sys.path.insert(0, str(_p))
import contacts  # noqa: E402

TALKABLE = ("aria", "banshee", "gwyn", "dushich", "lynx", "argus", "iris")
PROBE_TIMEOUT_S = 0.6
INTERVAL_S = 30
SAVING_INTERVAL_S = 300
TALK_FRESH_S = 120
POWER_MODE = Path("/var/lib/noobia/power-mode")


def talk_key(name: str) -> str | None:
    key = name.strip().lower().split()[0] if name.strip() else ""
    return key if key in TALKABLE else None


SSH_PORTS = (22, 2222)


def tcp_open(ip: str, port: int, timeout: float = PROBE_TIMEOUT_S) -> bool:
    try:
        with socket.create_connection((ip, port), timeout=timeout):
            return True
    except OSError:
        return False


def probe(entry: dict) -> dict:
    ip, ports = entry.get("ip"), [int(p) for p in entry.get("ports") or []]
    if not ip:
        return {"reachable": None, "probe": "no address on record"}
    if not ports:
        return {"reachable": None, "probe": f"{ip}: no probe port on record"}
    # One answer is enough. SSH ports go last: a bare TCP open there is logged by the Noob's
    # SSH server as a pre-auth visit, and Lynx's security sense counts those as probes.
    for p in sorted(ports, key=lambda p: p in SSH_PORTS):
        if tcp_open(ip, p):
            return {"reachable": True, "probe": f"{ip} answers on {p}"}
    return {"reachable": False, "probe": f"{ip} does not answer on {', '.join(map(str, ports))}"}


def build(talk: dict | None, here: str, self_name: str | None = None, talk_age: float | None = 0.0,
          syra: dict | None = None) -> dict:
    """The live book as seen from `here`. `talk` = forge-presence rows by key (or None)."""
    book = contacts.read()
    machines = {m["name"].lower(): m for m in book.get("machines", [])}
    people = []
    for entry in book["inhabitants"]:   # agents living on a machine are probed on its ports
        m = machines.get(str(entry.get("machine") or "").lower())
        if m and not entry.get("ports"):
            entry = {**entry, "ip": entry.get("ip") or m.get("ip"), "ports": m.get("ports")}
        people.append(entry)

    def check(entry):
        if entry.get("machine") == "Syra":
            verified = (syra or {}).get("online")
            detail = "Syra answered over pinned SSH" if verified else "Syra could not be verified"
            return {"reachable": verified, "probe": detail}
        return probe(entry)

    with ThreadPoolExecutor(max_workers=8) as pool:
        probes = list(pool.map(check, people))
    fresh = talk is not None and talk_age is not None and talk_age <= TALK_FRESH_S
    rows = []
    for entry, seen in zip(people, probes):
        name = entry["name"]
        row = {"name": name, "pronouns": entry.get("pronouns") or None, "who": entry.get("who"), "where": entry.get("machine") or entry.get("ip"),
               "address": entry.get("ip"), "route": entry.get("route"), **seen}
        if self_name and name.lower() == self_name.lower():
            row.update(reachable=True, probe="this is you", where="here")
        key = talk_key(name)
        if key:
            t = (talk or {}).get(key) or {}
            if fresh and t:
                row["message"] = {"can": bool(t.get("conversation_id")), "conversation_id": t.get("conversation_id"),
                                  "detail": t.get("detail")}
                if t.get("online") is not None:
                    row["online"] = bool(t["online"])
            else:
                row["message"] = {"can": None, "detail": "no fresh word from Nexus about open conversations"}
        else:
            row["message"] = None   # no Forge talk route yet
        if "online" not in row:
            row["online"] = row["reachable"]
        rows.append(row)
    return {"heartbeat": time.time(), "updated_at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "seen_from": here,
            "contacts": rows}


def summary_line(row: dict) -> str:
    state = {True: "online", False: "offline", None: "unknown"}[row.get("online")]
    if row.get("where") == "Syra":
        state = "host up" if row.get("reachable") else "unknown"
    msg = row.get("message")
    talk = "" if msg is None else ("  can message" if msg.get("can") else
                                    "  no open conversation" if msg.get("can") is False else "  message: unknown")
    return f"{row['name']:<13} {state:<8} {str(row.get('where') or '-'):<16}{talk}"


# -- device service --------------------------------------------------------------------------------
def power_saving() -> bool:
    try:
        return POWER_MODE.read_text().strip().lower().startswith("saving")
    except OSError:
        return False


def write_atomic(path: Path, data: dict) -> None:
    tmp = path.with_name(f".{path.name}.tmp")
    tmp.write_text(json.dumps(data))
    os.chmod(tmp, 0o600)
    tmp.replace(path)


def serve(self_name: str, base: Path, once: bool = False) -> int:
    base.mkdir(parents=True, exist_ok=True)
    stop = []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
    while not stop:
        try:
            pushed = json.loads((base / "presence.json").read_text())
        except (OSError, ValueError):
            pushed = None
        age = time.time() - pushed.get("heartbeat", 0) if pushed else None
        try:
            book = build((pushed or {}).get("noobs"), here=self_name, self_name=self_name, talk_age=age)
            book["nexus_age_s"] = None if age is None else int(age)
            write_atomic(base / "contacts.json", book)
        except Exception as exc:  # keep the service alive; the last good book stays in place
            print(f"live-contacts: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)
        if once:
            return 0
        wait = SAVING_INTERVAL_S if power_saving() else INTERVAL_S
        for _ in range(wait):
            if stop:
                break
            time.sleep(1)
    return 0


def read_book(base: Path | None) -> dict | None:
    paths = [base / "contacts.json"] if base else []
    paths.append(Path(os.environ.get("HOME", "/root")) / ".local/state/noobia/forge-presence.json")
    for path in paths:
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        book = data.get("contacts") if isinstance(data.get("contacts"), dict) else data
        if book.get("contacts") and time.time() - book.get("heartbeat", 0) <= 3 * SAVING_INTERVAL_S:
            return book
    return None


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = parser.add_subparsers(dest="cmd")
    s = sub.add_parser("serve")
    s.add_argument("--self", dest="self_name", required=True)
    s.add_argument("--dir", type=Path, required=True)
    s.add_argument("--once", action="store_true")
    sh = sub.add_parser("show")
    sh.add_argument("--dir", type=Path)
    sh.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    if args.cmd == "serve":
        return serve(args.self_name, args.dir, args.once)
    book = read_book(getattr(args, "dir", None))
    if not book:
        print("live-contacts: no fresh live contact book (is the service running?)")
        return 1
    if getattr(args, "json", False):
        print(json.dumps(book, indent=1, ensure_ascii=False))
        return 0
    print(f"seen from {book.get('seen_from')}, {int(time.time() - book['heartbeat'])} s ago")
    for row in book["contacts"]:
        print(summary_line(row))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
