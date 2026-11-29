#!/usr/bin/env python3
"""Persistent, bounded Neo reactions to local Iris observations."""

from __future__ import annotations

import argparse
from contextlib import closing
import fcntl
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import subprocess
import time
import uuid

DB = Path(os.environ.get("IRIS_NEO_SENSES_DB", "/home/noob/iris-senses.sqlite3"))
SCRIPTS = Path(os.environ.get("IRIS_AUTOMATION_SCRIPTS", "/home/noob/iris-automation-scripts"))
DISABLE = Path(os.environ.get("IRIS_AUTOMATION_DISABLE", "/home/noob/iris-automation-disable"))
NAME = re.compile(r"[a-z][a-z0-9_-]{0,39}\Z")


def connect(path=DB):
    db = sqlite3.connect(path, timeout=10)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=FULL")
    db.execute("CREATE TABLE IF NOT EXISTS automation_rules ("
               "name TEXT PRIMARY KEY, pattern TEXT NOT NULL, script TEXT NOT NULL, "
               "enabled INTEGER NOT NULL DEFAULT 1, cursor INTEGER NOT NULL DEFAULT 0)")
    db.execute("CREATE TABLE IF NOT EXISTS automation_runs ("
               "id TEXT PRIMARY KEY, rule TEXT NOT NULL, event_id TEXT NOT NULL, "
               "state TEXT NOT NULL, result TEXT NOT NULL, "
               "UNIQUE(rule,event_id))")
    return db


def check_rule(name: str, pattern: str, script: str, scripts=SCRIPTS):
    if not NAME.fullmatch(name) or not 1 <= len(pattern) <= 256:
        raise ValueError("invalid rule name or pattern length")
    if not NAME.fullmatch(script):
        raise ValueError("invalid script name")
    try:
        re.compile(pattern)
    except re.error as exc:
        raise ValueError(f"invalid regex: {exc}") from None
    path = Path(scripts) / (script + ".py")
    if not path.is_file() or path.is_symlink() or path.resolve().parent != Path(scripts).resolve():
        raise ValueError("staged automation script is missing or unsafe")


def set_rule(db, name: str, pattern: str, script: str, scripts=SCRIPTS):
    check_rule(name, pattern, script, scripts)
    newest = db.execute("SELECT coalesce(max(rowid),0) FROM events").fetchone()[0]
    with db:
        db.execute("INSERT INTO automation_rules(name,pattern,script,cursor) VALUES(?,?,?,?) "
                   "ON CONFLICT(name) DO UPDATE SET pattern=excluded.pattern, "
                   "script=excluded.script, enabled=1",
                   (name, pattern, script, newest))


def feedback(db, run_id: str, rule: str, event_id: str, state: str, result: str):
    feedback_id = "iris-" + uuid.uuid5(uuid.NAMESPACE_URL, "iris-rule:" + run_id).hex
    utc = time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())
    db.execute("INSERT OR IGNORE INTO events(id,utc,source,kind,raw,delivered) "
               "VALUES(?,?,?,?,?,0)", (feedback_id, utc, "neo.automation", "AUTOMATION_RESULT",
                                    json.dumps({"run_id": run_id, "rule": rule,
                                                "event_id": event_id, "state": state,
                                                "result": result[:1000]})))


def bounded_match(pattern: str, text: str) -> bool:
    def timeout(_signum, _frame):
        raise TimeoutError("automation regex timed out")
    previous = signal.signal(signal.SIGALRM, timeout)
    signal.setitimer(signal.ITIMER_REAL, 0.1)
    try:
        return re.search(pattern, text) is not None
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)


def run_once(db, scripts=SCRIPTS, disabled=DISABLE, runner=subprocess.run):
    if Path(disabled).exists():
        return {"state": "disabled", "runs": 0}
    # A killed process never silently repeats an action whose outcome is unknown.
    with db:
        interrupted = db.execute("SELECT id,rule,event_id FROM automation_runs "
                                 "WHERE state='running'").fetchall()
        for run_id, rule, event_id in interrupted:
            db.execute("UPDATE automation_runs SET state='unknown',result=? WHERE id=?",
                       ("execution interrupted", run_id))
            feedback(db, run_id, rule, event_id, "unknown", "execution interrupted")
    total = 0
    rules = db.execute("SELECT name,pattern,script,cursor FROM automation_rules WHERE enabled=1").fetchall()
    for name, pattern, script, cursor in rules:
        # Restrict matching to physical observations; results cannot feed themselves.
        rows = db.execute("SELECT rowid,id,utc,source,kind,raw FROM events WHERE rowid>? "
                          "AND (source='iris.esp32' OR source LIKE 'neo.%') "
                          "AND source!='neo.automation' ORDER BY rowid LIMIT 100",
                          (cursor,)).fetchall()
        for rowid, event_id, utc, source, kind, raw in rows:
            if total >= 5 or Path(disabled).exists():
                return {"state": "paused" if Path(disabled).exists() else "limit", "runs": total}
            try:
                matched = bounded_match(pattern, f"{source} {kind} {raw[:4096]}")
            except TimeoutError:
                with db:
                    feedback(db, "regex:" + name + ":" + event_id, name, event_id,
                             "failed", "regex timed out")
                    db.execute("UPDATE automation_rules SET cursor=? WHERE name=?", (rowid, name))
                continue
            if not matched:
                with db:
                    db.execute("UPDATE automation_rules SET cursor=? WHERE name=?", (rowid, name))
                continue
            run_id = uuid.uuid5(uuid.NAMESPACE_URL, f"iris-rule:{name}:{event_id}").hex
            if db.execute("SELECT 1 FROM automation_runs WHERE id=?", (run_id,)).fetchone():
                with db:
                    db.execute("UPDATE automation_rules SET cursor=? WHERE name=?", (rowid, name))
                continue
            path = Path(scripts) / (script + ".py")
            if not path.is_file() or path.is_symlink() or path.resolve().parent != Path(scripts).resolve():
                state, result = "failed", "script missing or unsafe"
                with db:
                    db.execute("INSERT INTO automation_runs VALUES(?,?,?,?,?)",
                               (run_id, name, event_id, state, result))
                    feedback(db, run_id, name, event_id, state, result)
                    db.execute("UPDATE automation_rules SET cursor=? WHERE name=?", (rowid, name))
                continue
            with db:
                db.execute("INSERT INTO automation_runs VALUES(?,?,?,?,?)",
                           (run_id, name, event_id, "running", ""))
                db.execute("UPDATE automation_rules SET cursor=? WHERE name=?", (rowid, name))
            try:
                payload = json.dumps({"id": event_id, "utc": utc, "source": source,
                                      "kind": kind, "raw": raw[:4096]})
                result_obj = runner(["python3", "-I", str(path)], input=payload,
                                    text=True, capture_output=True, timeout=3,
                                    cwd=str(scripts))
                state = "ok" if result_obj.returncode == 0 else "failed"
                result = (result_obj.stdout if state == "ok" else result_obj.stderr).strip()[:1000]
            except Exception as exc:
                state, result = "failed", f"{type(exc).__name__}: {exc}"[:1000]
            with db:
                db.execute("UPDATE automation_runs SET state=?,result=? WHERE id=?",
                           (state, result, run_id))
                feedback(db, run_id, name, event_id, state, result)
            total += 1
    return {"state": "ok", "runs": total}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--db", type=Path, default=DB)
    sub = parser.add_subparsers(dest="command", required=True)
    p = sub.add_parser("set")
    p.add_argument("name")
    p.add_argument("pattern")
    p.add_argument("script")
    p = sub.add_parser("disable")
    p.add_argument("name")
    sub.add_parser("list")
    sub.add_parser("run-once")
    sub.add_parser("loop")
    args = parser.parse_args()
    if args.command == "loop":
        lock_path = args.db.with_name("iris-automation.lock")
        with lock_path.open("a+b") as lock:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            while True:
                try:
                    with closing(connect(args.db)) as db:
                        result = run_once(db)
                    if result["runs"]:
                        print(json.dumps(result), flush=True)
                except (OSError, sqlite3.Error, ValueError) as exc:
                    print(json.dumps({"state": "error", "error": type(exc).__name__}), flush=True)
                    time.sleep(10)
                time.sleep(2)
    with closing(connect(args.db)) as db:
        if args.command == "set":
            set_rule(db, args.name, args.pattern, args.script)
            print(json.dumps({"rule": args.name, "state": "enabled"}))
        elif args.command == "disable":
            with db:
                db.execute("UPDATE automation_rules SET enabled=0 WHERE name=?", (args.name,))
            print(json.dumps({"rule": args.name, "state": "disabled"}))
        elif args.command == "list":
            print(json.dumps(db.execute("SELECT name,pattern,script,enabled FROM automation_rules").fetchall()))
        else:
            print(json.dumps(run_once(db)))


if __name__ == "__main__":
    main()
