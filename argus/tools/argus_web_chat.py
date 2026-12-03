#!/usr/bin/env python3
"""One serialized, read-only Codex conversation for Argus's Nexus page."""

import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
STATE = NOOBIA / "argus/data/web_chat_session.json"
LOCK = NOOBIA / "argus/data/web_chat.lock"
CODEX = Path.home() / ".local/bin/codex"
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\Z")


def chat(message):
    if not isinstance(message, str) or not message.strip() or len(message) > 4000:
        raise ValueError("message must contain 1..4000 characters")
    STATE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with LOCK.open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        session = None
        if STATE.exists():
            session = json.loads(STATE.read_text()).get("session_id")
            if not isinstance(session, str) or not UUID.fullmatch(session):
                raise ValueError("invalid saved chat session")
        if session:
            command = [str(CODEX), "exec", "resume", "--json", "--skip-git-repo-check",
                       session, "-"]
        else:
            command = [str(CODEX), "exec", "--json", "--skip-git-repo-check", "-s", "read-only",
                       "-c", 'approval_policy="never"', "-C", str(NOOBIA / "argus"), "-"]
        try:
            run = subprocess.run(command, input=message, text=True, capture_output=True,
                                 timeout=180, check=False)
        except subprocess.TimeoutExpired as exc:
            raise ValueError("Argus did not answer within three minutes") from exc
        if run.returncode:
            raise ValueError("Argus chat failed: " + run.stderr.strip()[-300:])
        reply = ""
        for line in run.stdout.splitlines():
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("type") == "thread.started" and not session:
                session = event.get("thread_id")
            if event.get("type") == "item.completed":
                item = event.get("item") or {}
                if item.get("type") == "agent_message":
                    reply = item.get("text", "")
        if not reply:
            raise ValueError("Argus returned no message")
        if session and UUID.fullmatch(session):
            temporary = STATE.with_suffix(".tmp")
            temporary.write_text(json.dumps({"session_id": session}))
            os.chmod(temporary, 0o600)
            temporary.replace(STATE)
        return {"reply": reply[:30000]}


def main():
    try:
        payload = json.loads(sys.stdin.buffer.read(8193))
        print(json.dumps(chat(payload.get("message")), ensure_ascii=False))
    except (OSError, ValueError, json.JSONDecodeError, AttributeError) as exc:
        print(f"argus-web-chat: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
