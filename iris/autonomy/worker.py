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

ROOT = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path.insert(0, str(ROOT / "common/autonomy"))
from agent.jobqueue import JobQueue  # noqa: E402

STATE = ROOT / "iris/private/autonomy"
KEY_FILE = Path("/home/aria/.config/noobia/gpt-oss-20b.api-key")
ENDPOINT = "http://127.0.0.1:8080/v1/chat/completions"
MODEL = "qwen3.8-27b"


def infer(prompt: str, *, endpoint=ENDPOINT, key_file=KEY_FILE, timeout=180) -> str:
    key = Path(key_file).read_text(encoding="utf-8").strip()
    identity = (ROOT / "iris/AGENTS.md").read_text(encoding="utf-8")[:8000]
    payload = {"model": MODEL, "max_tokens": 1024, "stream": False,
               "messages": [{"role": "system", "content": identity +
                             "\nSpeak to the observation in your own voice. Choose no physical action unless an authorized tool is available. Keep your response brief."},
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


def run_one(state_dir=STATE, inference=infer):
    state_dir = Path(state_dir)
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
            with sqlite3.connect(state_dir / "responses.sqlite3") as db:
                db.execute("PRAGMA journal_mode=WAL")
                db.execute("CREATE TABLE IF NOT EXISTS responses "
                           "(job_id TEXT PRIMARY KEY, created_utc TEXT NOT NULL DEFAULT CURRENT_TIMESTAMP, "
                           "event_ids TEXT NOT NULL, response TEXT NOT NULL)")
                prior = db.execute("SELECT response FROM responses WHERE job_id=?",
                                   (job_id,)).fetchone()
                answer = prior[0] if prior else inference(prompt)
                db.execute("INSERT OR IGNORE INTO responses(job_id,event_ids,response) VALUES(?,?,?)",
                           (job_id, json.dumps(event_ids), answer))
            queue.finish(job_id, True, answer)
            return {"state": "completed", "job_id": job_id, "event_ids": event_ids}
        except Exception as exc:
            queue.retry(job_id, delay_s=30)
            return {"state": "retry", "job_id": job_id, "error": type(exc).__name__}


if __name__ == "__main__":
    print(json.dumps(run_one()))
