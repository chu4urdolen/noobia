#!/usr/bin/env python3
"""Iris USB event capture on Neo and acknowledged SSH pull into Nexus.

No new network listener is opened. The ESP NRP/1 port remains private to USB.
"""

from __future__ import annotations

import argparse
import json
import os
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
            print(json.dumps({"total": total, "pending": pending or 0,
                              "db_bytes": db_path.stat().st_size}))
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
