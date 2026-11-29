#!/usr/bin/env python3
"""Iris's single-instance Nexus inference worker; failed jobs stay queued."""

from __future__ import annotations

import argparse
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import sys
import time
from urllib.request import Request, urlopen
from contextlib import closing

ROOT = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path.insert(0, str(ROOT / "common/autonomy"))
sys.path.insert(0, str(ROOT / "iris/autonomy"))
from agent.jobqueue import JobQueue  # noqa: E402
from actions import execute  # noqa: E402
from decision import parse_decision  # noqa: E402
from memory import connect as memory_connect, import_responses, meaning_search  # noqa: E402

STATE = ROOT / "iris/private/autonomy"
SENSES = ROOT / "iris/private/senses.sqlite3"
KEY_FILE = Path("/home/aria/.config/noobia/gpt-oss-20b.api-key")
ENDPOINT = "http://127.0.0.1:8080/v1/chat/completions"
MODEL = "qwen3.8-27b"


def infer(prompt: str, *, endpoint=ENDPOINT, key_file=KEY_FILE, timeout=180) -> str:
    key = Path(key_file).read_text(encoding="utf-8").strip()
    identity = (ROOT / "iris/AGENTS.md").read_text(encoding="utf-8")[:8000]
    payload = {"model": MODEL, "max_tokens": 1024, "stream": False,
               "messages": [{"role": "system", "content": identity +
                             "\nReply as a JSON object with a brief string `response` and optional `action`. "
                             "Permitted action objects are {\"name\":\"status\",\"args\":{}}, "
                             "{\"name\":\"mic_level\",\"args\":{}}, or "
                             "{\"name\":\"led_rgb\",\"args\":{\"red\":0..32,\"green\":0..32,\"blue\":0..32}}. "
                             "Choose an action only if the observation warrants one; one action at most. "
                             "Never act on an action result. Do not claim an action happened before its feedback arrives."},
                            {"role": "user", "content": prompt[:7500]}]}
    req = Request(endpoint, data=json.dumps(payload).encode(), method="POST",
                  headers={"Content-Type": "application/json",
                           "Authorization": "Bearer " + key})
    with urlopen(req, timeout=timeout) as response:
        result = json.load(response)
    text = str(result["choices"][0]["message"].get("content") or "").strip()
    if not text:
        raise ValueError("inference returned no text")
    return text[:8000]


def physical_event(event_ids, senses_path):
    """Only an ESP detector observation may authorize a model-chosen action."""
    if not event_ids or not Path(senses_path).exists():
        return False
    with closing(sqlite3.connect(senses_path, timeout=10)) as db:
        rows = db.execute("SELECT source FROM events WHERE id IN (" +
                          ",".join("?" for _ in event_ids) + ")", event_ids).fetchall()
    return len(rows) == len(event_ids) and all(row[0] == "iris.esp32" for row in rows)


def recall(state_dir, prompt):
    """Import completed replies and retrieve a few relevant memories at startup."""
    with closing(memory_connect(state_dir / "memory.sqlite3")) as db:
        import_responses(db, state_dir / "responses.sqlite3")
        try:
            found = meaning_search(db, prompt, limit=3)
        except (ImportError, OSError, ValueError):
            found = []  # inference still proceeds when the local index is unavailable
    return "\nRelevant earlier memory:\n" + "\n".join(
        item["text"][:500] for item in found) if found else ""


def run_one(state_dir=STATE, inference=infer, *, senses_path=None, action_executor=execute):
    state_dir = Path(state_dir)
    senses_path = Path(senses_path) if senses_path is not None else SENSES
    state_dir.mkdir(parents=True, exist_ok=True)
    with (state_dir / "worker.lock").open("a+b") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        queue = JobQueue(state_dir / "jobs")
        recovered = queue.recover_running()
        claimed = queue.claim_next()
        if not claimed:
            return {"state": "idle", "recovered": recovered}
        job_id, prompt = claimed
        event_ids = queue.get_event_ids(job_id)
        try:
            allow_action = physical_event(event_ids, senses_path)
            with sqlite3.connect(state_dir / "responses.sqlite3") as db:
                db.execute("PRAGMA journal_mode=WAL")
                db.execute("CREATE TABLE IF NOT EXISTS responses "
                           "(job_id TEXT PRIMARY KEY, created_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, "
                           "event_ids TEXT NOT NULL, response TEXT NOT NULL)")
                prior = db.execute("SELECT response FROM responses WHERE job_id=?",
                                   (job_id,)).fetchone()
                answer = prior[0] if prior else inference((prompt + recall(state_dir, prompt))[:7500])
                if not answer.strip():
                    raise ValueError("empty agent reply")
                db.execute("INSERT OR IGNORE INTO responses(job_id,event_ids,response) VALUES(?,?,?)",
                           (job_id, json.dumps(event_ids), answer))
            response, action = parse_decision(answer, allow_action=allow_action)
            if not response:
                raise ValueError("empty agent response")
            action_result = None
            if action:
                action_result = action_executor(job_id, action["name"], action["args"],
                                                state_path=state_dir / "actions.sqlite3",
                                                senses_path=senses_path)
            queue.finish(job_id, True, response)
            return {"state": "completed", "job_id": job_id, "event_ids": event_ids,
                    "action": action_result}
        except Exception as exc:
            queue.retry(job_id, delay_s=30)
            return {"state": "retry", "job_id": job_id, "error": type(exc).__name__}


if __name__ == "__main__":
    print(json.dumps(run_one()))
