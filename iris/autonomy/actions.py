#!/usr/bin/env python3
"""Bounded Iris actions over Neo's private USB gateway, with durable feedback."""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import shlex
import sqlite3
import subprocess
import uuid
from contextlib import closing
import fcntl

ROOT = Path(os.environ.get("NOOBIA", "/noobia"))
STATE = ROOT / "iris/private/autonomy"
SENSES = ROOT / "iris/private/senses.sqlite3"
NEO = os.environ.get("IRIS_NEO_HOST", "iris@127.0.0.1")
NEO_PORT = os.environ.get("IRIS_NEO_PORT", "2222")
NEO_HOST_KEY_ALIAS = os.environ.get("IRIS_NEO_HOST_KEY_ALIAS", "10.42.77.28")
KEY = os.environ.get("IRIS_NEO_SSH_KEY", "/home/aria/.ssh/noobia_neo")
REMOTE = "/home/iris/irisctl-usb"


def command_for(name: str, args: dict) -> list[str]:
    if name in ("status", "mic_level"):
        if args:
            raise ValueError("read action takes no arguments")
        return ["status"] if name == "status" else ["call", "MIC_LEVEL"]
    if name == "led_rgb":
        if set(args) != {"red", "green", "blue"}:
            raise ValueError("led_rgb needs red, green, blue")
        values = [args[color] for color in ("red", "green", "blue")]
        if any(type(value) is not int or not 0 <= value <= 32 for value in values):
            raise ValueError("LED channels must be integers 0..32")
        return ["call", "LED_RGB", *(str(value) for value in values)]
    raise ValueError("action is not allowed")


def invoke(command: list[str]) -> str:
    remote = shlex.join([REMOTE, "--timeout", "8", *command])
    argv = [
        "ssh", "-i", KEY, "-p", NEO_PORT,
        "-o", "BatchMode=yes", "-o", "IdentitiesOnly=yes",
        "-o", "StrictHostKeyChecking=yes", "-o", "ConnectTimeout=4",
    ]
    if NEO_HOST_KEY_ALIAS:
        argv += ["-o", f"HostKeyAlias={NEO_HOST_KEY_ALIAS}"]
    argv += [NEO, remote]
    result = subprocess.run(argv, capture_output=True, text=True, timeout=15)
    output = (result.stdout if result.returncode == 0 else result.stderr).strip()[:1000]
    if result.returncode:
        raise RuntimeError(output or f"Neo action failed with exit {result.returncode}")
    return output


def connect(path=STATE / "actions.sqlite3"):
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.execute("PRAGMA journal_mode=WAL")
    db.execute("PRAGMA synchronous=FULL")
    db.execute("CREATE TABLE IF NOT EXISTS actions ("
               "id TEXT PRIMARY KEY, name TEXT NOT NULL, arguments TEXT NOT NULL, "
               "state TEXT NOT NULL, result TEXT NOT NULL, "
               "utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP)")
    return db


def publish_feedback(db_path: Path, action_id: str, name: str, state: str, result: str):
    event_id = "iris-" + uuid.uuid5(uuid.NAMESPACE_URL, "iris-action:" + action_id).hex
    with closing(sqlite3.connect(db_path, timeout=10)) as senses:
        senses.execute("PRAGMA journal_mode=WAL")
        with senses:
            senses.execute("INSERT OR IGNORE INTO events(id,utc,source,kind,raw,delivered) "
                           "VALUES(?,strftime('%Y-%m-%dT%H:%M:%SZ','now'),?,?,?,0)",
                           (event_id, "iris.action", "ACTION_RESULT",
                            json.dumps({"action_id": action_id, "name": name,
                                        "state": state, "result": result[:1000]})))
    return event_id


def execute(action_id: str, name: str, args: dict, *, state_path=STATE / "actions.sqlite3",
            senses_path=SENSES, runner=invoke) -> dict:
    if not re.fullmatch(r"[a-zA-Z0-9_-]{1,80}", action_id):
        raise ValueError("invalid action ID")
    command = command_for(name, args)
    if (Path(state_path).parent / "disable").exists():
        raise RuntimeError("Iris autonomy is locally disabled")
    lock_path = Path(state_path).with_suffix(".lock")
    lock_path.parent.mkdir(parents=True, exist_ok=True)
    with lock_path.open("a+b") as lock, closing(connect(state_path)) as db:
        fcntl.flock(lock, fcntl.LOCK_EX)
        row = db.execute("SELECT name,arguments,state,result FROM actions WHERE id=?",
                         (action_id,)).fetchone()
        encoded = json.dumps(args, sort_keys=True)
        if row:
            if row[:2] != (name, encoded):
                raise ValueError("action ID reused for different command")
            state, result = row[2:]
        else:
            if name == "led_rgb" and db.execute(
                "SELECT 1 FROM actions WHERE name='led_rgb' AND "
                "strftime('%s','now') - strftime('%s',utc) < 60 LIMIT 1").fetchone():
                state, result = "rejected", "LED cooldown: one command per 60 seconds"
                with db:
                    db.execute("INSERT INTO actions(id,name,arguments,state,result) VALUES(?,?,?,?,?)",
                               (action_id, name, encoded, state, result))
                feedback_id = publish_feedback(Path(senses_path), action_id, name, state, result)
                return {"action_id": action_id, "state": state, "result": result,
                        "feedback_id": feedback_id}
            # A crash during execution leaves an explicit unknown result rather than
            # silently repeating a physical command.
            with db:
                db.execute("INSERT INTO actions(id,name,arguments,state,result) VALUES(?,?,?,?,?)",
                           (action_id, name, encoded, "unknown", "execution interrupted"))
            try:
                result = runner(command)
                state = "ok"
            except Exception as exc:
                state, result = "failed", f"{type(exc).__name__}: {exc}"[:1000]
            with db:
                db.execute("UPDATE actions SET state=?,result=? WHERE id=?",
                           (state, result, action_id))
    feedback_id = publish_feedback(Path(senses_path), action_id, name, state, result)
    return {"action_id": action_id, "state": state, "result": result,
            "feedback_id": feedback_id}


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action_id")
    parser.add_argument("name", choices=("status", "mic_level", "led_rgb"))
    parser.add_argument("--red", type=int)
    parser.add_argument("--green", type=int)
    parser.add_argument("--blue", type=int)
    args = parser.parse_args()
    colors = (args.red, args.green, args.blue)
    if args.name == "led_rgb":
        payload = dict(zip(("red", "green", "blue"), colors))
    elif any(value is not None for value in colors):
        parser.error("colors are only valid with led_rgb")
    else:
        payload = {}
    result = execute(args.action_id, args.name, payload)
    print(json.dumps(result))
    if result["state"] != "ok":
        raise SystemExit(1)


if __name__ == "__main__":
    main()
