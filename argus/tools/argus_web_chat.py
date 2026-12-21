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
HANDOFFS = NOOBIA / "argus/data/handoffs"
HANDOFF_REQUEST = """This page conversation is about to close, because a new one was asked for. It stays in your private history, \
read-only. Please leave yourself a short handoff. First line: a title for this conversation, at most 80 characters, \
without any markup. Then, only as far as they exist: unfinished work, decisions worth carrying forward, and the records \
to look at (Forge note numbers, ledger dates). Answer with the handoff only and start no new work."""
CODEX = Path.home() / ".local/bin/codex"
FORGE_TALK_STATE = Path.home() / ".local/state/noobia/forge-talk"
PROMISES = NOOBIA / "archive/promises"          # argus/PROMISES-LEDGER.md; the rest of the archive stays read-only
SECURITY = NOOBIA / "archive/security"          # Lynx's security lines, entrusted to him (LNX-91); opens once the folder exists
UUID = re.compile(r"[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}\Z")
# Local Qwen serves one request at a time and can queue behind Lynx for many minutes, so a long
# turn is normal. The bridge on Nexus (argus_bridge.py) waits a little longer than this.
TURN_LIMIT_S = 1800


class TurnCutOff(ValueError):
    """The turn ran out of time; it carries what Argus had said so far, so the turn is not lost."""

    def __init__(self, session, said):
        super().__init__(f"Argus did not finish within {TURN_LIMIT_S // 60} minutes")
        self.session, self.said = session, said


def saved_session():
    if not STATE.exists():
        return None
    session = json.loads(STATE.read_text()).get("session_id")
    if not isinstance(session, str) or not UUID.fullmatch(session):
        raise ValueError("invalid saved chat session")
    return session


def chat(message):
    if not isinstance(message, str) or not message.strip():
        raise ValueError("the message is empty")
    STATE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with LOCK.open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        session = saved_session()
        prompt = message
        handoffs = sorted(HANDOFFS.glob("*.md")) if not session and HANDOFFS.is_dir() else []
        if handoffs:
            prompt = (f"[This is a new page conversation. Your handoff from the last one is in {handoffs[-1]}, "
                      f"if you want to read it.]\n\n{message}")
        extra = {}
        try:
            session, reply = run_turn(session, prompt)
        except TurnCutOff as cut:
            # Log the turn anyway: the page and Forge talk show his last words and why they stop.
            session, extra = cut.session, {"cut_off": True}
            note = (f"[This turn was cut off after {TURN_LIMIT_S // 60} minutes, before Argus finished "
                    "(local Qwen was busy). Anything he meant to do after this point did not happen.]")
            reply = f"{cut.said}\n\n{note}" if cut.said else note + " He had sent no message yet."
        if session and UUID.fullmatch(session):
            temporary = STATE.with_suffix(".tmp")
            temporary.write_text(json.dumps({"session_id": session}))
            os.chmod(temporary, 0o600)
            temporary.replace(STATE)
            heartbeat()
        reply = reply[:30000]
        number = append_turn(message, reply, **extra)
        return {"reply": reply, "n": number, **extra}


def new_conversation():
    """Close the conversation: Argus writes a handoff, the log gets a dated title, the next message starts fresh."""
    STATE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with LOCK.open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("Argus is still answering; try again when he is done") from None
        session = saved_session()
        if not session:
            return {"closed": False, "why": "the conversation is already new"}
        try:
            handoff = run_turn(session, HANDOFF_REQUEST)[1].strip()[:8000]
            problem = None
        except (OSError, ValueError) as exc:  # out of tokens or no answer: the button must still work
            handoff, problem = "", str(exc)
        first = handoff.splitlines()[0].strip("#*_ \t") if handoff else ""
        title = first[:80] or "Conversation"
        row = {"event": "closed", "title": title, "handoff": handoff, "session_id": session}
        number = append_turn("", "", **row)
        if handoff:
            HANDOFFS.mkdir(mode=0o700, exist_ok=True)
            path = HANDOFFS / f"{time.strftime('%Y-%m-%d-%H%M%S')}.md"
            fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as file:
                file.write(handoff + "\n")
        STATE.unlink()
        OPEN.unlink(missing_ok=True)
        return {"closed": True, "n": number, "title": title, "handoff": bool(handoff), "problem": problem}


def writable():
    """Folders outside his workspace where Argus may write: his Forge outbox and his two ledgers."""
    return [arg for folder in (FORGE_TALK_STATE, PROMISES, SECURITY) if folder.is_dir()
            for arg in ("--add-dir", str(folder))]


def run_turn(session, message):
    """One Codex turn; returns the session id and Argus's reply."""
    if session:
        command = [str(CODEX), "exec", "-s", "workspace-write", *writable(),
                   "resume", "--json", "--skip-git-repo-check",
                   session, "-"]
    else:
        command = [str(CODEX), "exec", "--json", "--skip-git-repo-check", "-s", "workspace-write",
                   *writable(),
                   "-c", 'approval_policy="never"', "-C", str(NOOBIA / "argus"), "-"]
    try:
        run = subprocess.run(command, input=message, text=True, capture_output=True,
                             timeout=TURN_LIMIT_S, check=False)
    except subprocess.TimeoutExpired as exc:
        out = exc.stdout or ""
        if isinstance(out, bytes):  # TimeoutExpired keeps bytes even with text=True
            out = out.decode("utf-8", "replace")
        session, said, _ = read_events(out, session)
        raise TurnCutOff(session, said) from exc
    session, reply, failure = read_events(run.stdout, session)
    if run.returncode or not reply:
        # Codex reports a failed turn (such as a spent usage limit) on stdout, not stderr.
        why = failure or run.stderr.strip()[-300:] or "Argus returned no message"
        raise ValueError("Argus chat failed: " + why[:300])
    return session, reply


def read_events(stdout, session):
    """Codex's JSON events -> (session, his last message, failure reason)."""
    reply = ""
    failure = ""
    for line in stdout.splitlines():
        try:
            event = json.loads(line)
        except json.JSONDecodeError:
            continue
        if not isinstance(event, dict):
            continue
        if event.get("type") == "error":
            failure = str(event.get("message") or failure)
        if event.get("type") == "turn.failed":
            failure = str((event.get("error") or {}).get("message") or failure)
        if event.get("type") == "thread.started" and not session:
            session = event.get("thread_id")
        if event.get("type") == "item.completed":
            item = event.get("item") or {}
            if item.get("type") == "agent_message":
                reply = item.get("text", "")
    return session, reply, failure


def append_turn(message, reply, **extra):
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
    row = {"n": number, "at": time.time(), "text": message, "reply": reply, **extra}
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
    session = saved_session()
    if not session:
        return {"open": False}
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
        if sys.argv[1:] == ["--new"]:
            print(json.dumps(new_conversation(), ensure_ascii=False))
            return 0
        if len(sys.argv) == 3 and sys.argv[1] == "--history":
            print(json.dumps(history(int(sys.argv[2])), ensure_ascii=False))
            return 0
        if sys.argv[1:]:
            raise ValueError("unknown option")
        payload = json.loads(sys.stdin.buffer.read())
        print(json.dumps(chat(payload.get("message")), ensure_ascii=False))
    except (OSError, ValueError, json.JSONDecodeError, AttributeError) as exc:
        print(f"argus-web-chat: {exc}", file=sys.stderr)
        return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
