"""Bounded pinned-SSH access to Argus's page commands."""

import json
import os
from pathlib import Path
import shlex
import subprocess

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
TOOLS = NOOBIA / "argus/tools"
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
       "-o", "ConnectTimeout=5", "argus"]


class ArgusUnavailable(Exception):
    pass


def call(name, *args, payload=None, timeout=20):
    if name not in ("argus_web_records.py", "argus_web_chat.py"):
        raise ValueError("invalid Argus page command")
    remote = " ".join(shlex.quote(str(part)) for part in
                      ("python3", str(TOOLS / name), *args))
    command = SSH + [remote]
    try:
        completed = subprocess.run(command, input=payload, capture_output=True,
                                   timeout=timeout, check=False)
    except subprocess.TimeoutExpired as exc:
        raise ArgusUnavailable("Argus request timed out") from exc
    if completed.returncode:
        raise ArgusUnavailable(completed.stderr.decode("utf-8", "replace").strip()[-300:]
                               or "Argus request failed")
    try:
        return json.loads(completed.stdout)
    except json.JSONDecodeError as exc:
        raise ArgusUnavailable("Argus returned invalid JSON") from exc


def records(offset=0, query=""):
    return call("argus_web_records.py", "--offset", offset, "--query", query)


def ledgers():
    return call("argus_web_records.py", "--ledgers")


def memories(query=""):
    return call("argus_web_records.py", "--memories", "--query", query)


def new_conversation():
    return call("argus_web_chat.py", "--new", timeout=1815)  # Argus's own turn limit (TURN_LIMIT_S) is 1800 s


def chat(message):
    return call("argus_web_chat.py", payload=json.dumps({"message": message}).encode(), timeout=1815)  # Argus's own turn limit (TURN_LIMIT_S) is 1800 s


def heartbeat():
    return call("argus_web_chat.py", "--heartbeat", timeout=10)


def history(after=0):
    return call("argus_web_chat.py", "--history", after, timeout=10)
