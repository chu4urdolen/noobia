"""Bounded pinned-SSH access to Argus's page commands."""

import json
import os
from pathlib import Path
import shlex
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path.insert(0, str(NOOBIA))
from common.voice.pipelined_tts import speak_pipelined  # noqa: E402

TOOLS = NOOBIA / "argus/tools"
SSH = ["ssh", "-o", "BatchMode=yes", "-o", "StrictHostKeyChecking=yes",
       "-o", "ConnectTimeout=5", "argus"]


class ArgusUnavailable(Exception):
    pass


_speech = ThreadPoolExecutor(max_workers=1, thread_name_prefix="argus-voice")
ARGUS_VOICE_FLAG = Path.home() / ".config" / "noobia" / "argus-voice-on"


def argus_voice_enabled() -> bool:
    """Disabled by default until Argus finalizes his voice; enable via flag file or env."""
    env = os.environ.get("NOOBIA_ARGUS_SPEAK", "").strip().lower()
    if env in ("1", "true", "yes", "on"):
        return True
    if env in ("0", "false", "no", "off"):
        return False
    return ARGUS_VOICE_FLAG.is_file()


def _speak_reply(reply: str) -> None:
    try:
        speak_pipelined(reply, noob="argus")
    except Exception as exc:  # Speech must never discard Argus's written answer.
        print(f"[argus_voice] playback failed: {type(exc).__name__}: {exc}", flush=True)


def call(name, *args, payload=None, timeout=20):
    if name not in ("argus_web_records.py", "argus_web_chat.py", "argus_poems.py"):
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


def shelf(name, *args):
    """One of his books. Before its tool is on his Pi the page says so in plain words, not with a script's error."""
    try:
        return call(name, *args)
    except ArgusUnavailable as exc:
        if "unrecognized arguments" in str(exc) or "No such file" in str(exc):
            return {"waiting": "This book is not on Argus's Pi yet. It opens here after his next update."}
        raise


def book():
    return shelf("argus_web_records.py", "--book")


def poems(number=None):
    """The titles in his book of poems, or one whole poem."""
    return shelf("argus_poems.py", *(["list"] if number is None else ["show", int(number)]))


def new_conversation():
    return call("argus_web_chat.py", "--new", timeout=1815)  # Argus's own turn limit (TURN_LIMIT_S) is 1800 s


def chat(message, speak=True):
    """One turn of his page chat. speak=False for a Noob's Forge message: his own forge-say is already spoken."""
    result = call("argus_web_chat.py", payload=json.dumps({"message": message}).encode(), timeout=1815)  # Argus's own turn limit (TURN_LIMIT_S) is 1800 s
    if speak and argus_voice_enabled() and isinstance(result, dict) and isinstance(result.get("reply"), str) and result["reply"].strip():
        _speech.submit(_speak_reply, result["reply"])
    return result


def heartbeat():
    return call("argus_web_chat.py", "--heartbeat", timeout=10)


def history(after=0):
    return call("argus_web_chat.py", "--history", after, timeout=10)
