"""Chat with Iris from her Nexus page (/noob/iris).

A message goes into Iris's chat queue on her NanoPi the same way Forge talk delivers it
(forge_talk.deliver_iris); her written answer is read back from that job's .done file.
History is her own conversation file, filtered to the page's messages. Nothing is
stored on Nexus. Every SSH call is bounded."""

from __future__ import annotations

import json
import os
import re
import sys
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


def history(limit: int = 20) -> dict:
    """The page's exchanges from Iris's own conversation file, newest last."""
    raw = _ssh(f"cat {CONVERSATION}", timeout=15)
    try:
        turns = json.loads(raw).get("turns", [])
    except (json.JSONDecodeError, AttributeError):
        turns = []
    prefix = f"CHAT: {SENDER}: "
    rows = [{"ts": t.get("ts"), "message": t["prompt"][len(prefix):], "reply": t.get("reply", "")}
            for t in turns if isinstance(t, dict) and str(t.get("prompt", "")).startswith(prefix)]
    return {"turns": rows[-limit:]}
