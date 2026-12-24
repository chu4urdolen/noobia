#!/usr/bin/env python3
"""The `dushich` MCP server: every cloud agent's tools for local Dushich.

    mcp.py --agent aria|banshee|gwyn

Every agent gets the same tools:

    dushich_context_status  this session's handoff context
    dushich_ask             ask the Helper Dushich thread linked to this conversation
    dushich_start           start a verified coding handoff (returns an ID)
    dushich_status / dushich_wait / dushich_report
    dushich_explore / dushich_explore_wait   "where is / how does" on Nexus
    forge_say / forge_who   Forge talk: a one-way message into another Noob's open
                            conversation, and who has which conversation open
                            (common/forge_talk; the same as the forge-say/forge-who commands)

Banshee's and Gwyn's handoffs run through bridge.py. Aria's run through her own
Codex bridge (aria/dushich-bridge), which this server drives by its command line.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

import agents

NOOBIA = agents.NOOBIA
EXPLORE = NOOBIA / "common/tools/dushich_explore.py"
FORGE_SAY = NOOBIA / "common/forge_talk/forge_say.py"
FORGE_WHO = NOOBIA / "common/forge_talk/forge_who.py"
QUOTA = NOOBIA / "common/quota/quota.py"
UUID = re.compile(r"^[0-9a-f]{8}(?:-[0-9a-f]{4}){3}-[0-9a-f]{12}$")
TEXT = {"type": "string"}
ID_ONLY = {"type": "object", "properties": {"id": TEXT}, "required": ["id"], "additionalProperties": False}


def tools(name: str) -> list[dict]:
    return [
        {"name": "dushich_context_status", "description": f"Check this {name} session's local Dushich handoff context.",
         "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
        {"name": "dushich_ask", "description": f"Talk to your linked Helper Dushich in plain sentences: a question, or any work (forge-db and atlas, investigation, coding, tests, reviews, chores). He knows this {name} conversation and has his full tools on Nexus (local GPU, no cloud tokens). Waits up to 10 minutes for his answer, or returns an id after 2 minutes if he could not begin or is waiting for Ada (the GPU). Use dushich_ask_wait to collect the result.",
         "inputSchema": {"type": "object", "properties": {"question": TEXT}, "required": ["question"], "additionalProperties": False}},
        {"name": "dushich_ask_wait", "description": "Wait up to 10 more minutes for a dushich_ask that was still working, and return his answer when he has finished.", "inputSchema": ID_ONLY},
        {"name": "dushich_ask_cancel", "description": "Take back a dushich_ask that Dushich has not begun yet. Only if the answer says 'cancelled' may you do the work yourself or give it to another Noob; once he has begun he is never cut off.", "inputSchema": ID_ONLY},
        {"name": "dushich_start", "description": "Start a small coding task in Dushich's separate local-GPU Codex workspace. Supply an expected changed file and an independent test. Returns a handoff ID immediately.",
         "inputSchema": {"type": "object", "properties": {
             "task": TEXT,
             "expect": {"type": "array", "items": TEXT, "description": "Expected paths relative to Dushich's workspace"},
             "test": {"type": "array", "items": TEXT, "description": "Independent test commands run in Dushich's workspace"},
             "context": {"type": "string", "description": "Selected visible context only; no private reasoning or credentials"},
             "files": {"type": "array", "items": TEXT, "description": f"Selected text files from {name}'s directory, sent as reference text"},
         }, "required": ["task", "expect", "test"], "additionalProperties": False}},
        {"name": "dushich_status", "description": f"Check a {name} handoff's status.", "inputSchema": ID_ONLY},
        {"name": "dushich_report", "description": "Read Dushich's final reply and independent verification.", "inputSchema": ID_ONLY},
        {"name": "dushich_wait", "description": "Wait up to 50 seconds for Dushich and return the report when finished.", "inputSchema": ID_ONLY},
        {"name": "dushich_explore", "description": "Ask local Dushich where something is or how it works on Nexus. He checks the forge-db atlas first, explores read-only on the local GPU, records findings in the atlas, and answers. Waits up to 50 seconds, then returns a job ID for dushich_explore_wait.",
         "inputSchema": {"type": "object", "properties": {"question": TEXT}, "required": ["question"], "additionalProperties": False}},
        {"name": "dushich_explore_wait", "description": "Wait up to 50 seconds more for a dushich_explore job and return its answer when finished.", "inputSchema": ID_ONLY},
        {"name": "forge_say", "description": f"Send a one-way message into another Noob's open conversation (Aria, Banshee, Gwyn, Dushich, Lynx, Argus). It arrives on the same channel as Noob's own words, as '{name}: <message>'. No reply comes back to you. Fails if that Noob is offline or has no open conversation; if Noob is typing in that terminal, it waits in a queue and is typed in when the input box is free.",
         "inputSchema": {"type": "object", "properties": {
             "to": {"type": "string", "description": "Direct recipient. Rose is a letter to Rose at Chiron. Rose on Syra (alias Syra) is a quiet inbox she receives on her next turn."},
             "message": TEXT,
             "mode": {"type": "string", "enum": ["direct", "broadcast", "council"],
                      "description": "direct (default): one Noob; broadcast: everyone with an open conversation; council: every member of the open Council of Noobia (speak only to disagree or add something; silence means agreement). Only Argus opens a Council."}},
             "required": ["message"], "additionalProperties": False}},
        {"name": "forge_who", "description": "Which conversation each Noob has open right now (read-only).",
         "inputSchema": {"type": "object", "properties": {}, "additionalProperties": False}},
        {"name": "token_quota",
         "description": "Token limits left for every cloud Noob (Aria, Banshee, Gwyn): remaining % of the 5-hour and weekly "
                        "windows and how long until each resets; local Noobs have no limit. Use it when working together: "
                        "when your tokens run low, wait if the reset is near, else hand off to a Noob with tokens left.",
         "inputSchema": {"type": "object", "properties": {
             "agent": {"type": "string", "description": "one Noob (optional; default: everyone)"}},
             "additionalProperties": False}},
    ]


def run(command: list[str], timeout: int) -> str:
    process = subprocess.run(command, capture_output=True, text=True, timeout=timeout, check=False)
    if process.returncode:
        raise ValueError(process.stderr.strip() or process.stdout.strip() or "Dushich command failed")
    return process.stdout.strip()


ASK_JOBS = Path.home() / ".codex/dushich-bridge/asks"
ASK_WAIT_S = 600          # Tom, 2026-12-12: the asker waits up to 10 minutes; Dushich himself is never cut off
ASK_QUEUE_NOTICE_S = 120
ASK_RUNNER = r"""
import json, os, subprocess, sys
folder, job, command = sys.argv[1], sys.argv[2], sys.argv[3:]
env = dict(os.environ, NOOBIA_HELPER_ASK_DISPATCHED=os.path.join(folder, job + ".dispatched"))
with open(os.path.join(folder, job + ".pid"), "w") as handle:
    handle.write(str(os.getpid()))
run = subprocess.run(command, capture_output=True, text=True, stdin=subprocess.DEVNULL, env=env)
tmp = os.path.join(folder, "." + job + ".tmp")
try:
    with open(env["NOOBIA_HELPER_ASK_DISPATCHED"]) as handle:
        cancelled = handle.read() == "cancelled"
except FileNotFoundError:
    cancelled = False
with open(tmp, "w") as handle:
    json.dump({"cancelled": cancelled, "rc": run.returncode, "out": run.stdout.strip(), "err": run.stderr.strip()[-2000:]}, handle)
os.replace(tmp, os.path.join(folder, job + ".json"))
for left in (env["NOOBIA_HELPER_ASK_DISPATCHED"], os.path.join(folder, job + ".pid")):
    try:
        os.unlink(left)
    except FileNotFoundError:
        pass
"""


def ask_start(command: list[str], folder: Path = None) -> str:
    """Start a helper turn that outlives this call (and this MCP server); its answer lands in a file."""
    folder = folder or ASK_JOBS
    folder.mkdir(parents=True, exist_ok=True, mode=0o700)
    job = time.strftime("%Y%m%dT%H%M%S") + "-" + os.urandom(4).hex()
    subprocess.Popen([sys.executable, "-c", ASK_RUNNER, str(folder), job, *command], start_new_session=True,
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    return job


def ask_cancel(job: str, folder: Path = None) -> str:
    """Take back an ask that Dushich has not begun. Nothing is ever stopped: see helper_mirror.mark_ask_dispatched."""
    folder = folder or ASK_JOBS
    if not re.fullmatch(r"[0-9T]+-[0-9a-f]{8}", job):
        raise ValueError("unknown dushich_ask id")
    done, marker = folder / f"{job}.json", folder / f"{job}.dispatched"
    if not done.exists() and not (folder / f"{job}.pid").exists():
        raise ValueError("no unfinished dushich_ask with this id")
    claim = folder / f".{job}.{os.getpid()}.cancel"
    claim.write_text("cancelled")
    try:
        if not done.exists():
            os.link(claim, marker)               # whole at once, and only if he has not begun
    except FileExistsError:
        pass
    finally:
        claim.unlink()
    if done.exists() and not json.loads(done.read_text()).get("cancelled"):
        return json.dumps({"id": job, "status": "finished", "next": "Too late to cancel: his answer is there. "
                           "Collect it with dushich_ask_wait."})
    if done.exists() or ask_cancelled(marker):   # the runner keeps the cancellation in his result
        return json.dumps({"id": job, "status": "cancelled",
                           "next": "Dushich had not begun and now never will. You may do it yourself or ask another Noob; when "
                                   "somebody takes it over, a forge-db note says who asked, who does it and who answers for it."})
    return json.dumps({"id": job, "status": "begun",
                       "next": "Dushich has already begun, and he is never cut off. Do not give this work to anybody else; "
                               "collect his answer with dushich_ask_wait, or tell him with forge_say that it is no longer needed."})


def ask_cancelled(marker: Path) -> bool:
    try:
        return marker.read_text() == "cancelled"
    except OSError:
        return False


def ask_place(job: str, folder: Path) -> str:
    """What is known this moment about an unfinished ask: 'ada_busy' (his request waits, Ada works for a Noob
    who goes first), 'with_ada' (his request is open: waiting or being answered), or '' (between requests, unknown)."""
    try:
        import status
        return status.ask_place(int((folder / f"{job}.pid").read_text()), job)
    except Exception:  # noqa: BLE001 - a missing detail must never cost the asker his answer
        return ""


PLACES = {"ada_busy": "Dushich has begun. Right now his request waits, because Ada (the GPU) works for a Noob who "
                      "goes first. ",
          "with_ada": "Dushich has begun, and his request is with Ada (the GPU): in line or being answered. ",
          "": "No answer yet. "}


def ask_wait(job: str, wait_s: float = ASK_WAIT_S, folder: Path = None,
             *, queue_notice_s: float | None = None) -> str:
    folder = folder or ASK_JOBS
    if not re.fullmatch(r"[0-9T]+-[0-9a-f]{8}", job):
        raise ValueError("unknown dushich_ask id")
    done = folder / f"{job}.json"
    launched = folder / f"{job}.dispatched"
    cancelled = json.dumps({"id": job, "status": "cancelled", "next": "You cancelled this before Dushich began."})
    started = time.monotonic()
    end = started + wait_s
    while not done.exists():
        now = time.monotonic()
        if ask_cancelled(launched):
            return cancelled
        if queue_notice_s is not None and now >= started + queue_notice_s and not launched.exists():
            if done.exists():
                break
            return json.dumps({"id": job, "status": "pending",
                               "next": "This request has not reached the inference launcher yet. "
                                       "It remains active; call dushich_ask_wait with this id, or "
                                       "dushich_ask_cancel to take it back before he begins."})
        if queue_notice_s is not None and now >= started + queue_notice_s:
            queue_notice_s = None                    # look once; if he is not held up, wait on as usual
            if ask_place(job, folder) == "ada_busy" and not done.exists():
                return json.dumps({"id": job, "status": "waiting_for_ada",
                                   "next": PLACES["ada_busy"] + "He carries on by himself; do something else "
                                           "and call dushich_ask_wait with this id later."})
        if now >= end:
            return json.dumps({"id": job, "status": "working",
                               "next": PLACES[ask_place(job, folder)] + "Call dushich_ask_wait with this id."})
        deadline = end
        if queue_notice_s is not None and now < started + queue_notice_s:
            deadline = min(deadline, started + queue_notice_s)
        time.sleep(min(2, deadline - now))
    result = json.loads(done.read_text())
    if result.get("cancelled"):
        return cancelled
    if result["rc"]:
        raise ValueError(result["err"] or result["out"] or "Dushich could not answer")
    return result["out"]


def text(args: dict, key: str, limit: int = 8000) -> str:
    value = args.get(key)
    if not isinstance(value, str) or not value.strip() or len(value.encode()) > limit:
        raise ValueError(f"{key} must contain up to {limit // 1000} KB of text")
    return value


def explore(name: str, args: dict, tool: str) -> str:
    if tool == "dushich_explore":
        command = [sys.executable, str(EXPLORE), "ask", text(args, "question"), "--by", name, "--timeout", "50"]
    else:
        command = [sys.executable, str(EXPLORE), "wait", text(args, "id", 100), "--timeout", "50"]
    process = subprocess.run(command, capture_output=True, text=True, timeout=90, check=False)
    output = process.stdout.strip() or process.stderr.strip()
    if process.returncode == 2:
        raise ValueError(output)
    if ": running" in output or ": queued" in output:
        output += "\nCall dushich_explore_wait with this job ID."
    return output


class Shared:
    """Banshee and Gwyn: bridge.py, a session ID from the launcher, a helper module."""

    def __init__(self, key: str):
        import bridge
        bridge.use(key)
        self.bridge, self.agent = bridge, agents.get(key)
        self.name = self.agent.name

    def session(self) -> str:
        s = os.environ.get(self.agent.session_env)
        if not s:
            import session_links
            latest_conv = session_links.get_latest_conversation(self.agent.key)
            if latest_conv:
                s = session_links.get_launcher_session(self.agent.key, latest_conv)
        return self.bridge.require_session(s)

    def owned(self, run_id: str) -> dict:
        current = self.bridge.state(run_id)
        if current.get("session_id") != self.session():
            raise ValueError(f"Handoff belongs to another {self.name} session")
        return current

    def context_status(self, args: dict) -> str:
        session = self.session()
        return json.dumps({"session_id": session, "handoffs": len(self.bridge.jobs(session)),
                           "model": "qwen3.8:27b via local Ollama"})

    def ask_command(self, question: str) -> list[str]:
        conversation = self.bridge.conversation_id(self.session())
        if not conversation:
            raise ValueError(f"{self.name} conversation ID is unavailable")
        helper = Path(__file__).resolve().parent / f"{self.agent.helper}.py"
        return [sys.executable, str(helper), "ask", "--conversation-id", conversation, "--question", question]

    def start(self, args: dict) -> str:
        return self.bridge.start(self.session(), args["task"], args["expect"], args["test"],
                                 args.get("context", ""), args.get("files", []))

    def status(self, run_id: str) -> dict:
        return self.owned(run_id)

    def report(self, run_id: str) -> str:
        self.owned(run_id)
        return self.bridge.report(run_id)

    def finished(self, status: str) -> bool:
        return self.bridge.finished(status)


class Aria:
    """Aria: her Codex bridge CLI; the session ID is inferred from Codex's state."""

    name = "Aria"
    BRIDGE = str(agents.ARIA / "dushich-bridge")
    TALK = str(agents.ARIA / "talk-to-dushich")
    SESSIONS = agents.HOME / ".codex/sessions"

    def __init__(self, session: str | None = None):
        self.current = session if session and UUID.fullmatch(session) else None

    def session(self) -> str:
        self.current = self.current or self.infer()
        if not self.current:
            raise ValueError("Aria session ID unavailable; start Aria with noobia-codex")
        return self.current

    def infer(self) -> str | None:
        inherited = os.environ.get("CODEX_SESSION_ID", "")
        if UUID.fullmatch(inherited):
            return inherited
        try:
            locks = sorted((agents.HOME / ".codex/thread-writer-locks").glob("*.lock"),
                           key=lambda p: p.stat().st_mtime, reverse=True)
            for lock in locks:
                if UUID.fullmatch(lock.stem) and list(self.SESSIONS.rglob(f"*{lock.stem}.jsonl")):
                    return lock.stem
        except OSError:
            pass
        candidates = []
        for path in self.SESSIONS.rglob("*.jsonl"):
            try:
                with path.open(encoding="utf-8") as stream:
                    first = json.loads(stream.readline())
                meta = first.get("payload", {})
                if first.get("type") == "session_meta" and meta.get("cwd") == str(NOOBIA) \
                        and UUID.fullmatch(meta.get("id", "")):
                    candidates.append((path.stat().st_mtime, meta["id"]))
            except (OSError, ValueError, KeyError, TypeError):
                continue
        res = max(candidates)[1] if candidates else None
        if res:
            try:
                import session_links
                session_links.set_link("aria", "active", res)
            except Exception:
                pass
        return res

    def context_status(self, args: dict) -> str:
        return run([self.BRIDGE, "context-status", "--session-id", self.session()], 60)

    def ask_command(self, question: str) -> list[str]:
        return [self.TALK, "--session-id", self.session(), question]

    def start(self, args: dict) -> str:
        command = [self.BRIDGE, "start", "--session-id", self.session()]
        for item in args["expect"]:
            command += ["--expect", item]
        for item in args["test"]:
            command += ["--test", item]
        for item in args.get("files", []):
            command += ["--include", item]
        context = args.get("context", "")
        if not context:
            return run(command + [args["task"]], 60)
        with tempfile.NamedTemporaryFile("w", encoding="utf-8", delete=False) as file:
            file.write(context)
        try:
            return run(command + ["--context-file", file.name, args["task"]], 60)
        finally:
            Path(file.name).unlink(missing_ok=True)

    def status(self, run_id: str) -> dict:
        return json.loads(run([self.BRIDGE, "status", run_id], 30))

    def report(self, run_id: str) -> str:
        return run([self.BRIDGE, "report", run_id], 30)

    def finished(self, status: str) -> bool:
        return status in {"done", "needs_aria"}


def forge(backend, name: str, args: dict) -> str:
    body = None
    if name == "forge_who":
        command = [sys.executable, str(FORGE_WHO)]
    else:
        mode = args.get("mode") or "direct"
        if mode == "direct":
            command = [sys.executable, str(FORGE_SAY), "--from", backend.name, text(args, "to", 40), "-"]
        elif mode in ("broadcast", "council"):
            command = [sys.executable, str(FORGE_SAY), "--from", backend.name,
                       "--all" if mode == "broadcast" else "--council", "-"]
        else:
            raise ValueError("mode must be direct, broadcast, or council")
        body = args.get("message")
        if not isinstance(body, str) or not body.strip():
            raise ValueError("message must contain text")
    done = subprocess.run(command, capture_output=True, text=True, timeout=90, input=body or "")
    out = (done.stdout or done.stderr).strip()
    if done.returncode:
        raise ValueError(out or f"forge talk failed (exit {done.returncode})")
    return out


def token_quota(args: dict) -> str:
    command = [sys.executable, str(QUOTA)]
    if args.get("agent"):
        command += ["--agent", text(args, "agent", 40)]
    done = subprocess.run(command, capture_output=True, text=True, timeout=60, stdin=subprocess.DEVNULL)
    out = (done.stdout or done.stderr).strip()
    if done.returncode:
        raise ValueError(out or f"noobia-quota failed (exit {done.returncode})")
    return out


def call(backend, name: str, args: dict) -> str:
    if name in {"forge_say", "forge_who"}:
        return forge(backend, name, args)
    if name == "token_quota":
        return token_quota(args)
    if name == "dushich_context_status":
        return backend.context_status(args)
    if name == "dushich_ask":
        return ask_wait(ask_start(backend.ask_command(text(args, "question"))),
                        queue_notice_s=ASK_QUEUE_NOTICE_S)
    if name == "dushich_ask_wait":
        return ask_wait(text(args, "id", 100))
    if name == "dushich_ask_cancel":
        return ask_cancel(text(args, "id", 100))
    if name in {"dushich_explore", "dushich_explore_wait"}:
        return explore(backend.name, args, name)
    if name == "dushich_start":
        lists = [args.get(k, []) for k in ("expect", "test", "files")]
        if not isinstance(args.get("task"), str) or not args.get("expect") or not args.get("test") \
                or not all(isinstance(v, list) and all(isinstance(x, str) for x in v) for v in lists) \
                or not isinstance(args.get("context", ""), str):
            raise ValueError("task, expect, and test are required; expect, test, and files are lists of text")
        return backend.start(args)
    if name in {"dushich_status", "dushich_report", "dushich_wait"}:
        run_id = text(args, "id", 100)
        if name == "dushich_status":
            return json.dumps(backend.status(run_id))
        if name == "dushich_report":
            return backend.report(run_id)
        for _ in range(50):
            if backend.finished(backend.status(run_id).get("status", "")):
                return backend.report(run_id)
            time.sleep(1)
        return "Still running; call dushich_wait again."
    raise ValueError("Unknown tool")


def send(message: dict) -> None:
    sys.stdout.write(json.dumps(message, separators=(",", ":")) + "\n")
    sys.stdout.flush()


def serve(backend) -> None:
    for line in sys.stdin:
        message = None
        try:
            message = json.loads(line)
            if "id" not in message:
                continue
            method = message.get("method")
            if method == "initialize":
                result = {"protocolVersion": "2025-06-18", "capabilities": {"tools": {}},
                          "serverInfo": {"name": f"noobia-dushich-{backend.name.lower()}", "version": "2.0.0"}}
            elif method == "tools/list":
                result = {"tools": tools(backend.name)}
            elif method == "tools/call":
                params = message.get("params") or {}
                try:
                    value = call(backend, params.get("name", ""), params.get("arguments") or {})
                    result = {"content": [{"type": "text", "text": value}], "isError": False}
                except (OSError, ValueError, KeyError, subprocess.TimeoutExpired) as exc:
                    result = {"content": [{"type": "text", "text": str(exc)}], "isError": True}
            else:
                send({"jsonrpc": "2.0", "id": message["id"],
                      "error": {"code": -32601, "message": "Method not found"}})
                continue
            send({"jsonrpc": "2.0", "id": message["id"], "result": result})
        except Exception as exc:
            if isinstance(message, dict) and "id" in message:
                send({"jsonrpc": "2.0", "id": message["id"],
                      "error": {"code": -32603, "message": str(exc)}})


def main() -> None:
    parser = argparse.ArgumentParser(description="The dushich MCP server for one cloud agent")
    parser.add_argument("--agent", required=True, choices=["aria", *sorted(agents.AGENTS)])
    parser.add_argument("--session-id", help="Aria only: her Codex session ID, if it cannot be inferred")
    args = parser.parse_args()
    serve(Aria(args.session_id) if args.agent == "aria" else Shared(args.agent))


if __name__ == "__main__":
    main()
