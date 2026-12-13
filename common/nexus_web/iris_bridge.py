"""Chat with Iris from her Nexus page (/noob/iris).

A message goes into Iris's chat queue on her NanoPi the same way Forge talk delivers it
(forge_talk.deliver_iris); her written answer is read back from that job's .done file.
History is her own conversation file plus the forge_say messages she sent. Nothing is
stored on Nexus. Every SSH call is bounded."""

from __future__ import annotations

import json
import os
import re
import sqlite3
import sys
from datetime import datetime
from pathlib import Path

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path.insert(0, str(NOOBIA / "common/forge_talk"))
import forge_talk  # noqa: E402

# Iris reads her chat prompt as "CHAT: <sender>: <message>"; the sender says where the
# answer goes, so she answers in words instead of trying forge_say to Tom (he has no conversation).
SENDER = "Tom (on your Nexus page; your written reply is shown to him there)"
JOBS = "/home/iris/iris-noobia/jobs"
CONVERSATION = "/home/iris/iris-noobia/memory/conversation.json"
JOB_RE = re.compile(r"[0-9a-f]{32}")


class IrisUnavailable(RuntimeError):
    pass


def _ssh(command: str, timeout: int = 20, input: str | None = None) -> str:
    try:
        run = forge_talk._run(forge_talk.iris_ssh(command), timeout=timeout, input=input)
    except Exception as exc:  # timeout, missing ssh
        raise IrisUnavailable(f"Iris did not answer over SSH: {exc}") from exc
    if run.returncode:
        raise IrisUnavailable("Iris did not answer over SSH: " + (run.stderr.strip()[-200:] or f"exit {run.returncode}"))
    return run.stdout


def send(message: str) -> dict:
    message = message.strip()
    if not 1 <= len(message) <= 1500:
        raise ValueError("message must contain 1..1500 characters")
    try:
        detail = forge_talk.deliver_iris(SENDER, message)
    except Exception as exc:
        raise IrisUnavailable(str(exc)) from exc
    job = re.search(r"job ([0-9a-f]{32})", detail)
    if not job:
        raise IrisUnavailable("Iris took the message but gave no job id: " + detail[:200])
    return {"job": job.group(1)}


def job(job_id: str) -> dict:
    if not JOB_RE.fullmatch(job_id or ""):
        raise ValueError("bad job id")
    out = _ssh(f"cat {JOBS}/{job_id}.done 2>/dev/null || echo PENDING", timeout=15).strip()
    if out == "PENDING":
        return {"job": job_id, "done": False}
    try:
        d = json.loads(out)
    except json.JSONDecodeError:
        return {"job": job_id, "done": False}
    return {"job": job_id, "done": True, "ok": bool(d.get("ok")), "text": str(d.get("text", "")).strip()}


def _said(limit: int) -> list[dict]:
    """What Iris sent with forge_say, from Forge talk's delivery records on Nexus (read-only)."""
    try:
        conn = sqlite3.connect(f"file:{forge_talk.TALK_DB}?mode=ro", uri=True, timeout=2)
        try:
            rows = conn.execute("SELECT at, target, text FROM messages WHERE sender = 'Iris' "
                                "ORDER BY id DESC LIMIT ?", (limit,)).fetchall()
        finally:
            conn.close()
    except sqlite3.Error:
        return []
    out = []
    for at, target, text in reversed(rows):
        try:
            ts = datetime.fromisoformat(at).timestamp()
        except (TypeError, ValueError):
            continue
        text = re.sub(r"^Iris:\s*", "", text or "").strip()
        out.append({"kind": "forge_say", "ts": ts, "to": target, "text": text})
    return out


MARK = "---IRIS-JOBS---"


def _complete(reply: str, full: list[str]) -> str:
    """The full text of a reply her memory file clipped (a finished job that starts with it)."""
    head = " ".join(reply.split())
    if len(head) < 20:
        return reply
    for text in full:
        if " ".join(text.split()).startswith(head) and len(text) > len(reply):
            return text
    return reply


def _norm(text: str) -> str:
    return " ".join(str(text).split())[:120]


def history(limit: int = 40) -> dict:
    """Everything Iris said, newest last (Tom, 2026-12-13): her replies to prompts (the page's,
    other Noobs' chats, and her senses), and the messages she sent with forge_say. Both are
    spoken aloud on her speaker. ``turns`` keeps the page's own exchanges."""
    # Her memory file keeps only the start of each reply; the finished jobs keep the whole
    # text. One SSH call reads both, and each clipped reply is replaced by its full text.
    raw = _ssh(f"cat {CONVERSATION}; echo; echo {MARK}; cd {JOBS} && "
               "for f in $(ls -t -- *.done 2>/dev/null | head -60); do cat -- \"$f\"; echo; done", timeout=20)
    conv, _, done = raw.partition(MARK)
    try:
        turns = json.loads(conv).get("turns", [])
    except (json.JSONDecodeError, AttributeError):
        turns = []
    full = []
    for line in done.splitlines():
        try:
            text = str(json.loads(line).get("text", "")).strip()
        except (json.JSONDecodeError, AttributeError):
            continue
        if text:
            full.append(text)
    prefix = f"CHAT: {SENDER}: "
    page, items = [], []
    for t in turns:
        if not isinstance(t, dict):
            continue
        prompt, reply = str(t.get("prompt", "")), str(t.get("reply", ""))
        reply = _complete(reply, full)
        if prompt.startswith(prefix):
            row = {"ts": t.get("ts"), "message": prompt[len(prefix):], "reply": reply}
            page.append(row)
            items.append({"kind": "page", **row})
            continue
        chat = re.match(r"CHAT:\s*([^:]{1,80}):\s*(.*)", prompt, re.S)
        source, text = (chat.group(1).strip(), chat.group(2)) if chat else ("her senses", re.sub(r"^SENSE:\s*", "", prompt))
        items.append({"kind": "reply", "ts": t.get("ts"), "from": source,
                      "prompt": " ".join(text.split())[:300], "reply": reply})
    replies = {_norm(i["reply"]): i for i in items if i["kind"] == "reply"}
    for said in _said(limit):
        same = replies.get(_norm(said["text"]))
        if same is not None:          # her chat reply, routed back to its sender through Forge talk
            same["sent_to"] = said["to"]
        else:
            items.append(said)
    items.sort(key=lambda i: i.get("ts") or 0)
    return {"items": items[-limit:], "turns": page[-limit:]}
