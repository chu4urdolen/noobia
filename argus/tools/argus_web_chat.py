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
BOOT_STATE = NOOBIA / "argus/data/web_chat_boot.json"
HANDOFFS = NOOBIA / "argus/data/handoffs"
HANDOFF_REQUEST = """This page conversation is about to close, because a new one was asked for. It stays in your private history, \
read-only. Please leave yourself a short handoff. First line: a title for this conversation, at most 80 characters, \
without any markup. Then, only as far as they exist:
- unfinished work, decisions worth carrying forward, and records to look at (Forge note numbers, ledger dates);
- in-flight messages: what you have sent that is queued or undelivered, and open lines you are owed, so your next self does not double-send or forget;
- verify-on-waking list: things you could not yet see (lagging mirror/archive copies, pending notes) so your next self checks them and does not claim what it cannot see;
- state of the record: archived, pending, provenance, and where your copy lags;
- honesty line: 'not answered' where you are silent, evidence kept distinct from inference, and note if the clock was not verified against the network.
Answer with the handoff only and start no new work."""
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


def current_boot_id():
    try:
        return Path("/proc/sys/kernel/random/boot_id").read_text().strip()
    except OSError:
        return ""


def clock_synced():
    """True if systemd reports NTP sync, False if explicitly unsynced, None if unknown."""
    try:
        r = subprocess.run(["timedatectl", "show", "-p", "NTPSynchronized", "--value"],
                           capture_output=True, text=True, timeout=3)
        if r.returncode == 0:
            val = r.stdout.strip().lower()
            if val in ("yes", "no"):
                return val == "yes"
    except (OSError, subprocess.SubprocessError):
        pass
    return None


def absence_lines(limit=8):
    """Recent watcher/absence sense lines from local journald (bounded, read-only)."""
    try:
        r = subprocess.run(["journalctl", "-t", "noobia-sense", "--since", "-72h", "-n", "40",
                            "--no-pager", "-o", "cat"], capture_output=True, text=True, timeout=3)
        if r.returncode != 0:
            return []
        keep = [ln.strip() for ln in r.stdout.splitlines()
                if any(tok in ln for tok in ("nexus.silent", "clock.boot", "dark_s", "capture", "wake up"))]
        return keep[-limit:]
    except (OSError, subprocess.SubprocessError):
        return []


def last_log_info():
    """Return (last_turn_at, last_closed_had_handoff, last_closed_at) from LOG."""
    last_turn_at = None
    last_closed_had_handoff = None
    last_closed_at = 0.0
    if not LOG.exists():
        return last_turn_at, last_closed_had_handoff, last_closed_at
    try:
        with LOG.open("r", encoding="utf-8") as source:
            for line in source:
                try:
                    row = json.loads(line)
                except ValueError:
                    continue
                if row.get("event") == "closed":
                    last_closed_had_handoff = bool((row.get("handoff") or "").strip())
                    last_closed_at = float(row.get("at") or 0.0)
                elif row.get("at"):
                    last_turn_at = float(row["at"])
    except OSError:
        pass
    return last_turn_at, last_closed_had_handoff, last_closed_at


def queued_outbox_count():
    outbox = FORGE_TALK_STATE / "outbox"
    if not outbox.is_dir():
        return 0
    return sum(1 for _ in outbox.glob("[0-9]*.json"))


def opening_header(now=None, synced=None, watcher_lines=None):
    """Concise continuity header prepended to the first message of a fresh conversation (Argus, 2026-12-24)."""
    now = time.time() if now is None else now
    synced = clock_synced() if synced is None else synced
    watcher_lines = absence_lines() if watcher_lines is None else watcher_lines
    handoffs = sorted(HANDOFFS.glob("*.md")) if HANDOFFS.is_dir() else []
    last_at, last_had_handoff, _ = last_log_info()
    parts = ["This is a new page conversation."]
    if last_had_handoff is False:
        if handoffs:
            parts.append(f"No handoff was written when the last conversation closed; the last earlier handoff is in {handoffs[-1]} and may be old.")
        else:
            parts.append("No handoff was written when the last conversation closed.")
    elif handoffs:
        parts.append(f"Your handoff from the last one is in {handoffs[-1]}, if you want to read it.")
    clock_note = "" if synced is True else " (clock not verified against the network)"
    parts.append(f"Time now: {time.strftime('%Y-%m-%d %H:%M %Z', time.localtime(now))}{clock_note}.")
    if last_at:
        gap = max(0, int(now - last_at))
        gap_s = f"{gap // 3600}h {(gap % 3600) // 60}m" if gap >= 3600 else f"{gap // 60}m"
        parts.append(f"Last awake: {time.strftime('%Y-%m-%d %H:%M %Z', time.localtime(last_at))} ({gap_s} ago).")
    queued = queued_outbox_count()
    if queued:
        parts.append(f"In-flight Forge outbox messages waiting: {queued}.")
    if watcher_lines:
        parts.append("Watcher lines during absence:\n" + "\n".join("  " + ln for ln in watcher_lines))
    return "[" + "\n".join(parts) + "]"


def chat(message):
    if not isinstance(message, str) or not message.strip():
        raise ValueError("the message is empty")
    STATE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with LOCK.open("a+") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        session = saved_session()
        prompt = message
        if not session:
            prompt = f"{opening_header()}\n\n{message}"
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
            handoff = run_turn(session, HANDOFF_REQUEST)[1].strip()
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


def _save_boot_state(record):
    BOOT_STATE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    tmp = BOOT_STATE.with_suffix(".tmp")
    fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8") as file:
        json.dump(record, file, ensure_ascii=False)
        file.flush()
        os.fsync(file.fileno())
    tmp.replace(BOOT_STATE)


def _read_boot_state():
    try:
        return json.loads(BOOT_STATE.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def boot_pack(boot_id=None, limit_s=240):
    """Once per boot_id (never on a service restart): pack the previous conversation and start fresh.

    Never interrupts a running turn. Uses an existing handoff written this session only if no turn came
    more than 5 minutes after it; otherwise asks for a fresh one (naming the earlier file). Empty or
    failed handoffs keep the old conversation intact and say so plainly. Never truncates handoffs.
    """
    bid = (boot_id or current_boot_id()).strip()
    if not bid:
        raise ValueError("boot_id is unavailable")
    STATE.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with LOCK.open("a+") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return {"packed": False, "busy": True, "boot_id": bid,
                    "why": "Argus is still answering; old conversation kept"}
        prev = _read_boot_state()
        if prev.get("boot_id") == bid and prev.get("status") in ("packed", "already_new", "existing_handoff"):
            return {"packed": False, "already_handled": True, "boot_id": bid, "status": prev["status"]}
        session = saved_session()
        if not session:
            _save_boot_state({"boot_id": bid, "at": time.time(), "status": "already_new"})
            return {"packed": False, "boot_id": bid, "why": "the conversation is already new"}
        last_turn_at, _, last_closed_at = last_log_info()
        session_handoffs = [p for p in (sorted(HANDOFFS.glob("*.md")) if HANDOFFS.is_dir() else [])
                            if p.stat().st_mtime > last_closed_at + 5]
        fresh_existing = [p for p in session_handoffs
                          if last_turn_at is None or p.stat().st_mtime >= last_turn_at - 300]
        if fresh_existing:
            path = fresh_existing[-1]
            handoff = path.read_text(encoding="utf-8").strip()
            if handoff:
                first = handoff.splitlines()[0].strip("#*_ \t")
                title = first[:80] or path.stem
                number = append_turn("", "", event="closed", title=title, handoff=handoff,
                                     session_id=session, boot_id=bid, existing_handoff=str(path))
                STATE.unlink()
                OPEN.unlink(missing_ok=True)
                _save_boot_state({"boot_id": bid, "at": time.time(), "status": "existing_handoff", "handoff": str(path)})
                return {"packed": True, "existing_handoff": True, "n": number, "title": title,
                        "path": str(path), "boot_id": bid}
        prompt = HANDOFF_REQUEST
        if session_handoffs:
            prompt += f"\nNote: you wrote an earlier handoff at {session_handoffs[-1]} before later turns in this session."
        try:
            handoff = run_turn(session, prompt, limit_s=limit_s)[1].strip()
        except (OSError, ValueError) as exc:
            _save_boot_state({"boot_id": bid, "at": time.time(), "status": "failed", "problem": str(exc)})
            return {"packed": False, "kept_old": True, "boot_id": bid, "problem": str(exc)}
        if not handoff:
            problem = "Argus returned an empty handoff"
            _save_boot_state({"boot_id": bid, "at": time.time(), "status": "failed", "problem": problem})
            return {"packed": False, "kept_old": True, "boot_id": bid, "problem": problem}
        first = handoff.splitlines()[0].strip("#*_ \t")
        title = first[:80] or "Conversation"
        HANDOFFS.mkdir(mode=0o700, exist_ok=True)
        path = HANDOFFS / f"{time.strftime('%Y-%m-%d-%H%M%S')}.md"
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as file:
            file.write(handoff + "\n")
        number = append_turn("", "", event="closed", title=title, handoff=handoff,
                             session_id=session, boot_id=bid)
        STATE.unlink()
        OPEN.unlink(missing_ok=True)
        _save_boot_state({"boot_id": bid, "at": time.time(), "status": "packed", "handoff": str(path)})
        return {"packed": True, "n": number, "title": title, "handoff": True, "path": str(path), "boot_id": bid}


def writable():
    """Folders outside his workspace where Argus may write: his Forge outbox and his two ledgers."""
    return [arg for folder in (FORGE_TALK_STATE, PROMISES, SECURITY) if folder.is_dir()
            for arg in ("--add-dir", str(folder))]


def run_turn(session, message, limit_s=None):
    """One Codex turn; returns the session id and Argus's reply."""
    limit = TURN_LIMIT_S if limit_s is None else limit_s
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
                             timeout=limit, check=False)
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
        if sys.argv[1:2] == ["--boot-pack"]:
            rest = sys.argv[2:]
            bid, limit_s = None, 240
            i = 0
            while i < len(rest):
                if rest[i] == "--limit-s" and i + 1 < len(rest):
                    limit_s = int(rest[i + 1])
                    i += 2
                elif bid is None and not rest[i].startswith("--"):
                    bid = rest[i]
                    i += 1
                else:
                    raise ValueError("unknown option")
            print(json.dumps(boot_pack(bid, limit_s=limit_s), ensure_ascii=False))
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
