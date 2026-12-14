#!/usr/bin/env python3
"""Iris USB event capture on Neo and acknowledged SSH pull into Nexus.

No new network listener is opened. The ESP NRP/1 port remains private to USB.
"""

from __future__ import annotations

import argparse
import json
import os
import re
from datetime import datetime
from pathlib import Path
import socket
import sqlite3
import subprocess
import sys
import threading
import time
import uuid


NEO_DB = Path(os.environ.get("IRIS_NEO_SENSES_DB", "/home/noob/iris-senses.sqlite3"))
NEXUS_DB = Path(os.environ.get("IRIS_NEXUS_SENSES_DB", "/noobia/iris/private/senses.sqlite3"))
MAX_LINE = 4096
JOURNAL_UNITS = {"noob-neod.service", "noob-gpio-init.service",
                 "noob-ir-protocols.service", "iris-senses-neo.service",
                 "iris-gif-oled.service", "noob-display.service"}
NEO_OFFLINE = ("connection timed out", "no route to host", "connection refused", "network is unreachable",
               "host is down", "operation timed out")
JOURNAL_TAGS = {"neo-reverse-ssh", "irisctl-usb", "noob-neod",
                "iris-senses"}


def connect(path: Path) -> sqlite3.Connection:
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=FULL")
    db.execute("CREATE TABLE IF NOT EXISTS events (id TEXT PRIMARY KEY, utc TEXT NOT NULL, "
               "source TEXT NOT NULL, kind TEXT NOT NULL, raw TEXT NOT NULL, "
               "delivered INTEGER NOT NULL DEFAULT 0)")
    db.execute("CREATE INDEX IF NOT EXISTS events_pending ON events(delivered)")
    db.execute("CREATE TABLE IF NOT EXISTS meta (name TEXT PRIMARY KEY, value TEXT NOT NULL)")
    return db


def capture(db: sqlite3.Connection, source: str, kind: str, raw: str) -> str:
    event_id = "iris-" + uuid.uuid4().hex
    utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with db:
        db.execute("INSERT INTO events VALUES (?, ?, ?, ?, ?, 0)",
                   (event_id, utc, source, kind, raw[:MAX_LINE]))
    return event_id


def collect(db: sqlite3.Connection, host: str, port: int, retry: float,
            socket_path: str | None = None) -> None:
    was_online = None
    while True:
        try:
            if socket_path:
                sock = socket.socket(socket.AF_UNIX)
                sock.settimeout(5)
                sock.connect(socket_path)
                sock.sendall(b"SUBSCRIBE DURABLE\n")
            else:
                sock = socket.create_connection((host, port), timeout=5)
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
                for option, value in (("TCP_KEEPIDLE", 10),
                                      ("TCP_KEEPINTVL", 5),
                                      ("TCP_KEEPCNT", 3)):
                    if hasattr(socket, option):
                        sock.setsockopt(socket.IPPROTO_TCP, getattr(socket, option), value)
            with sock:
                sock.settimeout(None)
                if was_online is not True:
                    capture(db, "neo.usb", "COLLECTOR_UP" if socket_path else "LINK_UP",
                            socket_path or f"{host}:{port}")
                was_online = True
                with sock.makefile("rb") as stream:
                    while True:
                        line = stream.readline(MAX_LINE + 2)
                        if not line:
                            raise ConnectionError("ESP closed USB event stream")
                        if len(line) > MAX_LINE + 1:
                            while line and not line.endswith(b"\n"):
                                line = stream.readline(MAX_LINE + 2)
                            capture(db, "neo.usb", "OVERSIZE", "NRP line exceeds limit")
                            continue
                        raw = line.decode("utf-8", "replace").strip()
                        if raw.startswith("NRP/1 0 EVENT "):
                            kind = raw.split(" ", 4)[3]
                            capture(db, "iris.esp32", kind, raw)
                        elif socket_path and raw in ("BROKER/1 LINK_UP", "BROKER/1 LINK_DOWN"):
                            capture(db, "neo.usb", raw.split(" ", 1)[1], raw)
        except (OSError, ConnectionError) as exc:
            if was_online is not False:
                capture(db, "neo.usb", "LINK_DOWN", type(exc).__name__)
            was_online = False
            time.sleep(retry)


def poll_journal(db: sqlite3.Connection, limit: int = 100) -> int:
    cursor_row = db.execute("SELECT value FROM meta WHERE name='journal_cursor'").fetchone()
    command = ["journalctl", "--no-pager", "-o", "json"]
    if cursor_row:
        command += ["--after-cursor", cursor_row[0], "-n", "+" + str(limit)]
    else:
        command += ["--since", "5 minutes ago", "-n", str(limit)]
    result = subprocess.run(command, capture_output=True, text=True,
                            timeout=15, check=True)
    count = 0
    for line in result.stdout.splitlines():
        item = json.loads(line)
        cursor = item.get("__CURSOR")
        if not cursor:
            continue
        relevant = (item.get("_SYSTEMD_UNIT") in JOURNAL_UNITS or
                    item.get("SYSLOG_IDENTIFIER") in JOURNAL_TAGS or
                    item.get("_TRANSPORT") == "kernel")
        if not relevant:
            with db:
                db.execute("INSERT OR REPLACE INTO meta VALUES ('journal_cursor', ?)",
                           (cursor,))
            continue
        raw = str(item.get("MESSAGE", ""))
        source = "neo." + str(item.get("SYSLOG_IDENTIFIER") or
                              item.get("_COMM") or "journal")[:64]
        with db:
            event_id = "iris-" + uuid.uuid4().hex
            utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
            db.execute("INSERT INTO events VALUES (?, ?, ?, ?, ?, 0)",
                       (event_id, utc, source, "LOG", raw[:MAX_LINE]))
            db.execute("INSERT OR REPLACE INTO meta VALUES ('journal_cursor', ?)",
                       (cursor,))
        count += 1
    return count


def journal_loop(path: Path) -> None:
    db = connect(path)
    try:
        while True:
            try:
                poll_journal(db)
            except (OSError, ValueError, subprocess.SubprocessError, sqlite3.Error) as exc:
                capture(db, "neo.journal", "JOURNAL_ERROR", type(exc).__name__)
            time.sleep(10)
    finally:
        db.close()


def export(db: sqlite3.Connection, limit: int) -> None:
    for row in db.execute("SELECT id, utc, source, kind, raw FROM events "
                          "WHERE delivered=0 ORDER BY rowid LIMIT ?", (limit,)):
        print(json.dumps(dict(zip(("id", "utc", "source", "kind", "raw"), row)),
                         ensure_ascii=True))


def ack(db: sqlite3.Connection, ids: list[str]) -> None:
    if not ids or any(not i.startswith("iris-") or len(i) != 37 for i in ids):
        raise ValueError("expected Iris event IDs")
    with db:
        db.executemany("UPDATE events SET delivered=1 WHERE id=?", ((i,) for i in ids))



FEED_DEFAULT_KINDS = {"MIC_LOUDNESS_RISE": 20, "ULTRASONIC_CHANGE": 20, "LOG": 20}
FEED_MIC_KINDS = {"MIC_LOUDNESS_RISE", "MIC_RISE"}
FEED_SPEECH_LEAD_S = 120.0        # covers a short utterance missed between timer ticks
FEED_SPEECH_QUIET_S = 10.0        # and this far after it (her tail, room echo)
FEED_LOG_ALERT = re.compile(r"\b(error|failed|failure|warning|critical)\b", re.I)
FEED_MAX_LIMIT = 100
FEED_DEFAULT_LIMIT = 20
FEED_DEFAULT_COOLDOWN_S = 300.0
FEED_DEFAULT_FRESH_S = 1800.0
FEED_TEXT_MAX = 300
FEED_CURSOR_NAME = "feed"
FEED_SAY_LOCK = Path(os.environ.get("IRIS_SAY_LOCK", "/var/lib/noobia/iris/say.lock"))


def _utc_to_epoch(value: str) -> float | None:
    if not value:
        return None
    try:
        text = str(value).strip()
        if text.endswith("Z"):
            text = text[:-1] + "+00:00"
        return datetime.fromisoformat(text).timestamp()
    except (ValueError, TypeError):
        return None


def parse_feed_kinds(spec: str) -> dict:
    kinds = {}
    for part in str(spec or "").split(","):
        part = part.strip()
        if not part:
            continue
        name, sep, value = part.partition("=")
        name, value = name.strip(), value.strip()
        if not sep or not name.isascii() or not name or any(not (c.isalpha() or c == "_") for c in name):
            raise ValueError(f"bad feed kind: {part!r}")
        if not value.isdigit() or not 0 <= int(value) <= 99:
            raise ValueError(f"bad feed priority: {part!r}")
        kinds[name] = int(value)
    if not kinds:
        raise ValueError("no feed kinds given")
    return kinds


def _clean_feed_text(raw: str) -> str:
    text = str(raw or "")
    if text.startswith("NRP/1 0 EVENT "):
        text = text[len("NRP/1 0 EVENT "):]
    text = " ".join(text.split())
    if len(text) > FEED_TEXT_MAX:
        text = text[:FEED_TEXT_MAX].rstrip()
    return text


def feed_line(priority: int, kind: str, event_id: str, utc: str, raw: str,
              source: str = "iris.esp32") -> str:
    """One canonical view line. Sense/event must match Iris's installed patterns
    (`iris_esp` / `mic_loudness_rise`, `ultrasonic_change` in autonomy/patterns.json),
    so the ranker, cooldowns and to_noob routing apply exactly as for live senses."""
    if isinstance(priority, bool) or not isinstance(priority, int) or not (0 <= priority <= 99):
        raise ValueError(f"feed priority out of range: {priority!r}")
    sense = "iris_neo" if kind == "LOG" else "iris_esp"
    event = "log_alert" if kind == "LOG" else str(kind).lower()
    if kind == "LOG" and not source.startswith("neo."):
        raise ValueError("LOG feed source must be Neo journal")
    if kind != "LOG" and source != "iris.esp32":
        raise ValueError("ESP feed source mismatch")
    if not re.fullmatch(r"[a-z0-9_]{1,24}", event):
        raise ValueError(f"bad feed event name: {kind!r}")
    if not event_id.startswith("iris-") or len(event_id) != 37:
        raise ValueError("bad feed event id")
    line = f"NOOBIA P{priority} {sense} {event} id={event_id}"
    text = _clean_feed_text(raw)
    if text:
        line += " | " + text
    tagged = "noobia-sense: " + line
    if len(tagged.encode("utf-8")) > 512:
        raise ValueError("feed line exceeds view byte limit")
    return tagged


def _ensure_feed_tables(db: sqlite3.Connection) -> None:
    db.execute("CREATE TABLE IF NOT EXISTS processing ("
               "id TEXT PRIMARY KEY, kind TEXT NOT NULL, state TEXT NOT NULL, "
               "handled_epoch REAL NOT NULL, handled_utc TEXT NOT NULL)")
    db.execute("CREATE TABLE IF NOT EXISTS feed_state (name TEXT PRIMARY KEY, value INTEGER NOT NULL)")


def _cursor(db: sqlite3.Connection) -> int | None:
    _ensure_feed_tables(db)
    row = db.execute("SELECT value FROM feed_state WHERE name=?", (FEED_CURSOR_NAME,)).fetchone()
    return None if row is None else int(row[0])


def _seed_cursor(db: sqlite3.Connection) -> int:
    """First run starts at the current max rowid: the backlog is history, never fed."""
    cur = _cursor(db)
    if cur is not None:
        return cur
    max_row = int(db.execute("SELECT COALESCE(MAX(rowid), 0) FROM events").fetchone()[0])
    with db:
        db.execute("INSERT INTO feed_state (name, value) VALUES (?, ?)", (FEED_CURSOR_NAME, max_row))
    return max_row


def _recent_handled(db: sqlite3.Connection, cutoff_epoch: float) -> set:
    _ensure_feed_tables(db)
    return {row[0] for row in db.execute(
        "SELECT DISTINCT kind FROM processing WHERE state='fed' AND handled_epoch > ?", (cutoff_epoch,))}


def _speech_last(say_lock: Path | None, now_epoch: float) -> float | None:
    """When her speaker last finished (iris_say stamps the shared say.lock on finish),
    or now while it still holds the lock. None when no lock file and nothing to check."""
    if say_lock is None:
        return None
    last = None
    try:
        last = say_lock.stat().st_mtime
    except OSError:
        last = None
    try:
        fh = open(say_lock, "a")
    except OSError:
        return last                           # cannot open (missing dir, no permission): no signal
    try:
        import fcntl
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            return now_epoch                  # held: she is speaking right now
        fcntl.flock(fh, fcntl.LOCK_UN)
    finally:
        fh.close()
    return last


def _in_speech_window(epoch: float | None, speech_last: float | None) -> bool:
    if speech_last is None:
        return False
    if epoch is None:
        return True                           # untimed while speech activity is known: stay quiet
    return (speech_last - FEED_SPEECH_LEAD_S) <= epoch <= (speech_last + FEED_SPEECH_QUIET_S)


def feed(db, view, disable_file, limit: int, kinds: dict,
         cooldown_s: float, fresh_s: float, say_lock: Path | None = None) -> dict:
    """Feed whitelisted fresh relay events into the autonomy view. The feed owns its own
    cursor (feed_state) and audit trail (processing); it never reads or writes
    events.delivered, which belongs to the Nexus archive sync. The view is appended and
    fsync'd before the cursor advances, so a crash costs at most one duplicate batch."""
    limit = max(1, min(int(limit), FEED_MAX_LIMIT))
    if disable_file is not None and Path(disable_file).exists():
        return {"disabled": True, "fed": 0, "skipped": 0, "stale": 0, "recent": 0,
                "self_speech": 0, "rows": 0, "view": str(view),
                "cursor": _cursor(db)}
    now_epoch = time.time()
    cursor = _seed_cursor(db)
    handled = _recent_handled(db, now_epoch - cooldown_s)
    speech = _speech_last(say_lock if say_lock is not None else FEED_SAY_LOCK, now_epoch)
    rows = db.execute("SELECT rowid, id, utc, source, kind, raw FROM events "
                      "WHERE rowid > ? ORDER BY rowid ASC LIMIT ?", (cursor, limit)).fetchall()
    summary = {"disabled": False, "fed": 0, "skipped": 0, "stale": 0, "recent": 0,
               "self_speech": 0, "rows": len(rows), "view": str(view), "cursor": cursor}
    lines: list[str] = []
    decisions: list[tuple[str, str, str]] = []
    in_batch: set = set()
    max_row = cursor
    for rowid, event_id, utc, source, kind, raw in rows:
        epoch = _utc_to_epoch(utc)
        age = (now_epoch - epoch) if epoch is not None else (fresh_s + 1)
        if kind not in kinds or (kind == "LOG" and (not source.startswith("neo.") or
                                                   not FEED_LOG_ALERT.search(raw or ""))) or (kind != "LOG" and source != "iris.esp32"):
            state = "skipped"
        elif kind in FEED_MIC_KINDS and _in_speech_window(epoch, speech):
            state = "self_speech"
        elif age > fresh_s:
            state = "stale"
        elif kind in handled or kind in in_batch:
            state = "recent"
        else:
            lines.append(feed_line(kinds[kind], kind, event_id, utc or "", raw or "", source))
            in_batch.add(kind)
            state = "fed"
        decisions.append((event_id, kind, state))
        summary[state] = summary.get(state, 0) + 1
        max_row = max(max_row, rowid)
    if lines:
        Path(view).parent.mkdir(parents=True, exist_ok=True)
        with open(view, "a", encoding="utf-8") as fh:
            for entry in lines:
                fh.write(entry + "\n")
            fh.flush()
            os.fsync(fh.fileno())
    now_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    with db:
        for event_id, kind, state in decisions:
            db.execute("INSERT OR REPLACE INTO processing (id, kind, state, "
                       "handled_epoch, handled_utc) VALUES (?, ?, ?, ?, ?)",
                       (event_id, kind, state, now_epoch, now_utc))
        if rows:
            db.execute("UPDATE feed_state SET value=? WHERE name=?", (max_row, FEED_CURSOR_NAME))
    summary["cursor"] = int(max_row)
    return summary


def sweep(db) -> dict:
    """Advance the feed cursor past whatever backlog has piled up since the last run and
    audit the newest rows in processing. Never touches events.delivered (Nexus sync owns
    it) and replays nothing into the view."""
    _ensure_feed_tables(db)
    cursor = _seed_cursor(db)
    max_row = int(db.execute("SELECT COALESCE(MAX(rowid), 0) FROM events").fetchone()[0])
    skipped = 0
    if max_row > cursor:
        now_epoch = time.time()
        now_utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
        rows = db.execute("SELECT id, kind FROM events WHERE rowid > ? "
                          "ORDER BY rowid DESC LIMIT 500", (cursor,)).fetchall()
        with db:
            for event_id, kind in rows:
                db.execute("INSERT OR REPLACE INTO processing (id, kind, state, "
                           "handled_epoch, handled_utc) VALUES (?, ?, ?, ?, ?)",
                           (event_id, kind, "superseded", now_epoch, now_utc))
            db.execute("UPDATE feed_state SET value=? WHERE name=?", (max_row, FEED_CURSOR_NAME))
        skipped = max_row - cursor
    return {"superseded": int(skipped), "cursor": int(max_row)}


def ingest(db: sqlite3.Connection, rows: list[dict]) -> list[str]:
    ids = []
    with db:
        for row in rows:
            if set(row) != {"id", "utc", "source", "kind", "raw"}:
                raise ValueError("bad event envelope")
            if not isinstance(row["id"], str) or not row["id"].startswith("iris-"):
                raise ValueError("bad event ID")
            db.execute("INSERT OR IGNORE INTO events VALUES (?, ?, ?, ?, ?, 0)",
                       tuple(row[k] for k in ("id", "utc", "source", "kind", "raw")))
            ids.append(row["id"])
    return ids


def sync(db: sqlite3.Connection, remote: str, key: str, remote_script: str,
         remote_db: str, limit: int, port: int | None = None,
         host_key_alias: str | None = None) -> int:
    ssh = ["ssh", "-i", key, "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
           "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=5"]
    if port is not None:
        ssh.extend(("-p", str(port)))
    if host_key_alias is not None:
        ssh.extend(("-o", f"HostKeyAlias={host_key_alias}"))
    ssh.append(remote)
    base = ["python3", remote_script, "--db", remote_db]
    fetched = subprocess.run(ssh + base + ["export", "--limit", str(limit)],
                             capture_output=True, text=True, timeout=20, check=True)
    rows = [json.loads(line) for line in fetched.stdout.splitlines()]
    ids = ingest(db, rows)
    if ids:
        subprocess.run(ssh + base + ["ack", *ids], capture_output=True,
                       text=True, timeout=20, check=True)
    return len(ids)


def neo_is_offline(exc: Exception) -> bool:
    """True when SSH could not reach Neo at all; a refused key or a failing script on Neo stays an error."""
    return (isinstance(exc, subprocess.CalledProcessError) and exc.returncode == 255
            and any(text in (exc.stderr or "").lower() for text in NEO_OFFLINE))


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("collect")
    p.add_argument("--host", default="192.168.77.1")
    p.add_argument("--port", type=int, default=4242)
    p.add_argument("--socket", help="local NRP broker Unix socket; direct USB remains a rollback route")
    p.add_argument("--retry", type=float, default=3)
    p.add_argument("--journal", action="store_true", help="also capture Neo journal")
    p = sub.add_parser("export")
    p.add_argument("--limit", type=int, default=100)
    p = sub.add_parser("ack")
    p.add_argument("ids", nargs="+")
    p = sub.add_parser("sync")
    p.add_argument("--remote", default="noob@10.42.77.28")
    p.add_argument("--port", type=int, help="SSH port (default: 22)")
    p.add_argument("--host-key-alias", help="pinned SSH host identity for a tunnel")
    p.add_argument("--key", default="/home/aria/.ssh/noobia_neo")
    p.add_argument("--remote-script", default="/home/noob/iris-senses-relay.py")
    p.add_argument("--remote-db", default=str(NEO_DB))
    p.add_argument("--limit", type=int, default=100)
    p = sub.add_parser("feed")
    p.add_argument("--view", type=Path,
                   default=Path("/home/iris/iris-noobia/autonomy/senses.log"))
    p.add_argument("--disable-file", type=Path,
                   default=Path("/home/iris/iris-noobia/autonomy/disable"))
    p.add_argument("--limit", type=int, default=FEED_DEFAULT_LIMIT)
    p.add_argument("--kinds", default=",".join(f"{k}={v}" for k, v in FEED_DEFAULT_KINDS.items()))
    p.add_argument("--cooldown-s", type=float, default=FEED_DEFAULT_COOLDOWN_S)
    p.add_argument("--fresh-s", type=float, default=FEED_DEFAULT_FRESH_S)
    p.add_argument("--say-lock", type=Path, default=None,
                   help="iris_say lock; mic events around it are her own voice (default: $IRIS_SAY_LOCK or /var/lib/noobia/iris/say.lock)")
    p = sub.add_parser("sweep")
    p.add_argument("--confirm", action="store_true")
    sub.add_parser("status")
    sub.add_parser("journal-once")
    args = parser.parse_args()
    default_db = (NEXUS_DB if args.command == "sync" or
                  (args.command == "status" and Path("/noobia").exists())
                  else NEO_DB)
    db_path = args.db or default_db
    db = connect(db_path)
    try:
        if args.command == "collect":
            if args.journal:
                threading.Thread(target=journal_loop, args=(args.db or NEO_DB,),
                                 daemon=True).start()
            collect(db, args.host, args.port, args.retry, args.socket)
        elif args.command == "journal-once":
            print(json.dumps({"captured": poll_journal(db)}))
        elif args.command == "feed":
            print(json.dumps(feed(db, args.view, args.disable_file, args.limit,
                                  parse_feed_kinds(args.kinds),
                                  args.cooldown_s, args.fresh_s, args.say_lock)))
        elif args.command == "sweep":
            if not args.confirm:
                print(json.dumps({"superseded": 0, "note": "requires --confirm"}))
            else:
                print(json.dumps(sweep(db)))
        elif args.command == "export":
            export(db, max(1, min(args.limit, 1000)))
        elif args.command == "ack":
            ack(db, args.ids)
        elif args.command == "sync":
            print(json.dumps({"received": sync(db, args.remote, args.key,
                                               args.remote_script, args.remote_db,
                                               max(1, min(args.limit, 1000)),
                                               args.port, args.host_key_alias)}))
        else:
            total, pending = db.execute("SELECT count(*), sum(delivered=0) FROM events").fetchone()
            out = {"total": total, "pending": pending or 0, "db_bytes": db_path.stat().st_size}
            cur = db.execute("SELECT value FROM feed_state WHERE name=?",
                             (FEED_CURSOR_NAME,)).fetchone()
            if cur is not None:
                out["feed_cursor"] = cur[0]
            print(json.dumps(out))
        return 0
    except (OSError, ValueError, subprocess.SubprocessError, sqlite3.Error) as exc:
        if args.command == "sync" and neo_is_offline(exc):
            # Events wait on Neo until it is back, so a switched-off Neo is not a failure.
            print(json.dumps({"received": 0, "neo": "offline"}))
            return 0
        print(f"iris senses: {exc}", file=sys.stderr)
        return 1
    finally:
        db.close()


if __name__ == "__main__":
    raise SystemExit(main())
