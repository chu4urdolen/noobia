#!/usr/bin/env python3
"""One serialized Codex conversation for Argus's Nexus page."""

import fcntl
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
STATE = NOOBIA / "argus/data/web_chat_session.json"
LOCK = NOOBIA / "argus/data/web_chat.lock"
OPEN = NOOBIA / "argus/data/web_chat_open.json"
LOG = NOOBIA / "argus/data/web_chat_log.jsonl"
CODEX = Path.home() / ".local/bin/codex"
FORGE_TALK_STATE = Path.home() / ".local/state/noobia/forge-talk"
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
            command = [str(CODEX), "exec", "-s", "workspace-write", "--add-dir", str(FORGE_TALK_STATE),
                       "resume", "--json", "--skip-git-repo-check",
                       session, "-"]
        else:
            command = [str(CODEX), "exec", "--json", "--skip-git-repo-check", "-s", "workspace-write",
                       "--add-dir", str(FORGE_TALK_STATE),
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
            heartbeat()
        reply = reply[:30000]
        number = append_turn(message, reply)
        return {"reply": reply, "n": number}


def append_turn(message, reply):
    """Append one completed turn while the chat lock is held."""
    number = 1
    needs_newline = False
    if LOG.exists():
        with LOG.open("rb") as source:
            source.seek(0, os.SEEK_END)
            size = source.tell()
            if size:
                source.seek(max(0, size - 65536))
                tail = source.read()
                needs_newline = not tail.endswith(b"\n")
                for raw in reversed(tail.splitlines()):
                    try:
                        previous = json.loads(raw)
                        number = int(previous["n"]) + 1
                        break
                    except (ValueError, KeyError, TypeError):
                        continue
    row = {"n": number, "at": time.time(), "text": message, "reply": reply}
    data = (b"\n" if needs_newline else b"") + (json.dumps(row, ensure_ascii=False) + "\n").encode()
    fd = os.open(LOG, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
    try:
        os.fchmod(fd, 0o600)
        if os.write(fd, data) != len(data):
            raise OSError("short chat log write")
        os.fsync(fd)
    finally:
        os.close(fd)
    return number


def history(after):
    """Read at most 50 completed turns without waiting for the chat lock."""
    if not 0 <= after <= 1000000000:
        raise ValueError("invalid history cursor")
    items = []
    if LOG.exists():
        with LOG.open("r", encoding="utf-8") as source:
            for line in source:
                try:
                    row = json.loads(line)
                    if row["n"] <= after:
                        continue
                except (ValueError, KeyError, TypeError):
                    continue
                items.append(row)
                if len(items) == 50:
                    break
    return {"items": items, "next_after": items[-1]["n"] if items else after}


def heartbeat():
    """Publish the saved session without waiting for an active Codex turn."""
    if not STATE.exists():
        return {"open": False}
    session = json.loads(STATE.read_text()).get("session_id")
    if not isinstance(session, str) or not UUID.fullmatch(session):
        raise ValueError("invalid saved chat session")
    payload = {"session_id": session, "heartbeat": time.time()}
    temporary = OPEN.with_suffix(f".{os.getpid()}.tmp")
    temporary.write_text(json.dumps(payload))
    os.chmod(temporary, 0o600)
    temporary.replace(OPEN)
    return {"open": True}


def main():
    try:
        if sys.argv[1:] == ["--heartbeat"]:
            print(json.dumps(heartbeat()))
            return 0
        if len(sys.argv) == 3 and sys.argv[1] == "--history":
            print(json.dumps(history(int(sys.argv[2])), ensure_ascii=False))
            return 0
        if sys.argv[1:]:
            raise ValueError("unknown option")
        payload = json.loads(sys.stdin.buffer.read(8193))
        print(json.dumps(chat(payload.get("message")), ensure_ascii=False))
    except (OSError, ValueError, json.JSONDecodeError, AttributeError) as exc:
        print(f"argus-web-chat: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
