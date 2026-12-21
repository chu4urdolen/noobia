#!/usr/bin/env python3
"""What is Dushich doing right now, and for whom?  (`dushich-status`)

Read-only and cheap. The truth comes from Ollama's own sockets: every TCP
connection to 127.0.0.1:11434 is mapped to the process that opened it (`ss`),
and that process and its parents say who asked (Aria, Banshee, Gwyn, Solo
Dushich, or the LAN proxy for Lynx and other LAN callers). Ollama's side of
each socket says what the request is doing:

  answering   Ollama is streaming a reply right now
  waiting     the request arrived and no reply has been sent since
  idle        keep-alive connection with no request in flight (ignored)

Ollama runs with OLLAMA_NUM_PARALLEL=1 and serves requests in arrival order,
so the streaming request (or, if none streams, the one waiting longest) is
being worked on and the others are queued behind it by waiting time.

States, per agent (Aria, Banshee, Gwyn):
  task | answering | reading | exploring | summarizing | working
                  Ollama is working on this agent's request, or the agent has
                  a live Dushich job between model calls (running a command)
  queued #N       this agent's request is N-th in Ollama's line
  loading         this agent's request is first but Qwen is not in VRAM yet
  needs <agent>   nothing live; this agent's last handoff ended blocked < 12 h ago
  with <who>      nothing for this agent: Dushich is working for <who> (the
                  request Ollama is on now), so this agent's next call waits
  idle            Ollama has nothing to do
  offline         Ollama does not answer on 127.0.0.1:11434

    dushich-status                 # one line per agent, then Ollama's line
    dushich-status --agent gwyn    # one line
    dushich-status --json          # requests, jobs, and per-agent states
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
import urllib.request

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
HOME = Path(os.environ.get("HOME", "/home/aria"))
OLLAMA = "http://127.0.0.1:11434"
OLLAMA_PORT = 11434
QUEUE_PORT = 11435  # the proxy where Dushich's requests wait for Ada
MODEL = "qwen3.8:27b"
AGENTS = ("aria", "banshee", "gwyn")
REVIEW_HOURS = 12
STREAMING_MS = 3000  # Ollama sent reply data this recently: it is answering now
NAMES = {"aria": "Aria", "banshee": "Banshee", "gwyn": "Gwyn", "dushich": "Solo",
         "aigel": "Aigel", "lan": "LAN"}  # who Dushich is with, on a status line
RUN = re.compile(r"^\d{8}T\d{6}Z-[0-9a-f]{8}$")
LABELS = {"task": "task", "ask": "answering", "mirror": "reading", "explore": "exploring",
          "summarize": "summarizing", "exec": "working", "solo": "solo", "lan": "LAN",
          "aigel": "Aigel", "other": "busy"}


# -- processes ----------------------------------------------------------------
def read_processes(proc: str = "/proc") -> dict[int, dict]:
    """pid -> {ppid, start (clock ticks since boot), argv} for every readable process."""
    found = {}
    for entry in os.scandir(proc):
        if not entry.name.isdigit():
            continue
        try:
            with open(f"{entry.path}/stat", "rb") as stream:
                stat = stream.read().decode("utf-8", "replace")
            with open(f"{entry.path}/cmdline", "rb") as stream:
                argv = [a.decode("utf-8", "replace") for a in stream.read().split(b"\0") if a]
        except OSError:
            continue
        fields = stat[stat.rfind(")") + 2:].split()  # the command name may hold spaces or ')'
        try:
            found[int(entry.name)] = {"ppid": int(fields[1]), "start": int(fields[19]), "argv": argv}
        except (IndexError, ValueError):
            continue
    return found


def is_mind(argv: list[str]) -> bool:
    """A process that is Dushich working non-interactively on someone's behalf."""
    if not argv:
        return False
    if os.path.basename(argv[0]) == "codex" and "--oss" in argv and "exec" in argv:
        return True
    return any(a.endswith("dushich_summarizer.py") for a in argv[:2])


def _agent_flag(argv: list[str]) -> str:
    for i, arg in enumerate(argv[:-1]):
        if arg == "--agent":
            return argv[i + 1].lower()
    return ""


def classify(argv: list[str]) -> tuple[str, str] | None:
    """(agent, kind) when this process tells who asked Dushich and why, else None."""
    if not argv:
        return None
    joined = " ".join(argv[:3])
    if "ollama-proxy.py" in joined:
        return "lan", "lan"
    if "aigel_intake.py" in joined or "nexus_web.py" in joined:  # Aigel thinking on Qwen
        return "aigel", "aigel"
    if os.path.basename(argv[0]) == "codex" and "--oss" in argv and "exec" not in argv:
        return "dushich", "solo"
    if "bridge.py" in joined and "--agent" in argv:
        return _agent_flag(argv), ("task" if "_worker" in argv else "ask")
    if "aria/dushich-bridge" in joined:
        return "aria", ("task" if "_worker" in argv else "ask")
    if "helper_mirror.py" in joined:
        return "aria", "mirror"
    if "helper_banshee.py" in joined:
        return "banshee", ("mirror" if "watch" in argv or "sync" in argv else "ask")
    if "helper_gwyn.py" in joined:
        return "gwyn", "ask"
    if "dushich_explore.py" in joined:
        return "", "explore"
    if "mcp.py" in joined and "--agent" in argv:
        return _agent_flag(argv), "ask"
    return None


def agent_clis(procs: dict[int, dict]) -> dict[int, str]:
    """Each agent CLI's pid -> agent, found as the parent of its `mcp.py --agent X`."""
    return {p["ppid"]: _agent_flag(p["argv"]) for p in procs.values()
            if "mcp.py" in " ".join(p["argv"][:3]) and "--agent" in p["argv"]}


def attribute(pid: int, procs: dict[int, dict], clis: dict[int, str]) -> tuple[str, str]:
    """(agent, kind) for a process: itself first, then its parents."""
    own = procs.get(pid, {}).get("argv", [])
    summarizer = any(a.endswith("dushich_summarizer.py") for a in own[:2])
    cursor, seen = pid, set()
    while cursor > 1 and cursor in procs and cursor not in seen:
        seen.add(cursor)
        hit = classify(procs[cursor]["argv"])
        if hit:
            return hit
        if cursor in clis and cursor != pid:  # `dushich exec` straight from an agent's shell
            return clis[cursor], ("summarize" if summarizer else "exec")
        cursor = procs[cursor]["ppid"]
    return "", ("summarize" if summarizer else "other")


def jobs(procs: dict[int, dict]) -> list[dict]:
    """Live non-interactive Dushich jobs; a mind started inside another is the same job.

    A job may sit between model calls (running a command), so it says only that
    an agent has Dushich at work, never where anyone stands in Ollama's line.
    """
    clis = agent_clis(procs)
    minds = {pid for pid, p in procs.items() if is_mind(p["argv"])}
    found = []
    for pid in minds:
        cursor, nested, seen = procs[pid]["ppid"], False, set()
        while cursor > 1 and cursor in procs and cursor not in seen:
            seen.add(cursor)
            if cursor in minds:
                nested = True
                break
            cursor = procs[cursor]["ppid"]
        if nested:
            continue
        agent, kind = attribute(pid, procs, clis)
        found.append({"pid": pid, "agent": agent, "kind": kind, "start": procs[pid]["start"]})
    return sorted(found, key=lambda j: (j["start"], j["pid"]))


# -- Ollama's sockets ------------------------------------------------------------
_PEER = re.compile(r"\S+:(\d+)\s*$")
_PID = re.compile(r"pid=(\d+)")


def _ss(args: list[str]) -> str:
    return subprocess.run(["ss", "-tnH", *args], capture_output=True, text=True,
                          timeout=3, check=True).stdout


def read_sockets() -> tuple[str, str]:
    """(Ollama-side `ss -ti` text, client-side `ss -tp` text) for port 11434."""
    port = str(OLLAMA_PORT)
    server = _ss(["-i", "state", "established", f"( sport = :{port} )"])
    client = _ss(["-p", "state", "established", f"( dport = :{port} )"])
    return server, client


def _number(info: str, key: str) -> int | None:
    found = re.search(rf"\b{key}:(\d+)", info)
    return int(found.group(1)) if found else None


def parse_sockets(server: str, client: str) -> list[dict]:
    """Requests in flight: [{'port', 'pid', 'state': 'answering'|'waiting', 'waited_ms'}]."""
    owners = {}
    for line in client.splitlines():
        fields = line.split()
        if len(fields) >= 4 and (pid := _PID.search(line)):
            try:
                owners[int(fields[2].rsplit(":", 1)[1])] = int(pid.group(1))
            except (IndexError, ValueError):
                continue
    found = []
    lines = server.splitlines()
    for i, line in enumerate(lines):
        if line[:1].isspace() or not line.strip():
            continue
        head = line.split()
        if len(head) < 4:
            continue
        peer = _PEER.search(head[3])
        info = lines[i + 1] if i + 1 < len(lines) and lines[i + 1][:1].isspace() else ""
        if not peer:
            continue
        sent = _number(info, "bytes_sent") or _number(info, "bytes_acked") or 0
        received = _number(info, "bytes_received") or 0
        last_sent, last_received = _number(info, "lastsnd"), _number(info, "lastrcv")
        if received == 0 or last_sent is None or last_received is None:
            continue
        if sent == 0 or last_received < last_sent:
            state, waited = "waiting", last_received      # request in, no reply since
        elif last_sent <= STREAMING_MS:
            state, waited = "answering", last_received    # reply streaming out now
        else:
            continue                                      # idle keep-alive
        port = int(peer.group(1))
        found.append({"port": port, "pid": owners.get(port), "state": state, "waited_ms": waited})
    return found


def ollama_line(requests: list[dict]) -> list[dict]:
    """Ollama's line, first = being answered: streaming first, then longest waiting."""
    return sorted(requests, key=lambda r: (r["state"] != "answering", -r["waited_ms"]))


def ask_place(runner: int, job: str, procs: dict[int, dict] | None = None, client: str | None = None,
              gpu: dict | None = None) -> str:
    """Where the ask run by process `runner` stands: 'ada_busy', 'with_ada' or '' (see mcp.ask_place).

    Dushich's requests go to the queue on :11435. Its holder tells for whom Ada works; when that is
    not the 'low' lane, every open request there is certainly waiting. No place in line is claimed.
    """
    procs = read_processes() if procs is None else procs
    if job not in procs.get(runner, {}).get("argv", []):   # finished, or the pid now belongs to somebody else
        return ""
    if client is None:
        client = _ss(["-p", "state", "established", f"( dport = :{QUEUE_PORT} )"])
    for pid in map(int, re.findall(r"pid=(\d+)", client)):
        seen = set()
        while pid > 1 and pid in procs and pid not in seen:
            if pid == runner:
                if gpu is None:
                    with urllib.request.urlopen(f"http://127.0.0.1:{QUEUE_PORT}/gpu/status", timeout=3) as reply:
                        gpu = json.load(reply)
                return "ada_busy" if gpu.get("holder") in ("lynx", "high") else "with_ada"
            seen.add(pid)
            pid = procs[pid]["ppid"]
    return ""


def hidden_owner(procs: dict[int, dict], proc: str = "/proc") -> int | None:
    """The one recognizable process of ours whose sockets `ss` cannot show.

    A service granted a capability (Aigel's port-112 server has
    CAP_NET_BIND_SERVICE) is not dumpable, so its /proc/PID/fd is closed to
    its own user and `ss -p` shows its sockets with no owner. When exactly one
    such process is also one `classify` recognizes, an ownerless socket is its.
    """
    uid, found = os.getuid(), []
    for pid, p in procs.items():
        if pid == os.getpid() or classify(p["argv"]) is None:
            continue
        try:
            if os.stat(f"{proc}/{pid}").st_uid != uid:
                continue
            fds = os.listdir(f"{proc}/{pid}/fd")
            if fds:
                os.readlink(f"{proc}/{pid}/fd/{fds[0]}")
        except PermissionError:
            found.append(pid)
        except OSError:
            continue
    return found[0] if len(found) == 1 else None


def requests_now(procs: dict[int, dict]) -> list[dict]:
    """Ollama's current line with every request attributed to its agent."""
    clis = agent_clis(procs)
    line = ollama_line(parse_sockets(*read_sockets()))
    if any(r["pid"] is None for r in line):
        hidden = hidden_owner(procs)
        for request in line:
            if request["pid"] is None and hidden is not None:
                request["pid"] = hidden
    for request in line:
        request["agent"], request["kind"] = (attribute(request["pid"], procs, clis)
                                             if request["pid"] else ("", "other"))
    return line


# -- Ollama and handoffs ---------------------------------------------------------
_OLLAMA_CACHE: list = [0.0, None]


def ollama_state(timeout: float = 0.5, ttl: float = 15.0) -> dict:
    """{'up': bool, 'loaded': bool} from /api/ps, cached for `ttl` seconds."""
    now = time.monotonic()
    if _OLLAMA_CACHE[1] is not None and now - _OLLAMA_CACHE[0] < ttl:
        return _OLLAMA_CACHE[1]
    try:
        with urllib.request.urlopen(OLLAMA + "/api/ps", timeout=timeout) as reply:
            models = json.loads(reply.read().decode("utf-8")).get("models") or []
        value = {"up": True, "loaded": any((m.get("name") or m.get("model")) == MODEL for m in models)}
    except (OSError, ValueError):
        value = {"up": False, "loaded": False}
    _OLLAMA_CACHE[:] = [now, value]
    return value


def handoff_dirs(agent: str) -> Path:
    if agent == "aria":
        return HOME / ".codex/dushich-bridge"
    return NOOBIA / ("gwyn-app-nub" if agent == "gwyn" else agent) / "private/task-runs"


def blocked_handoff(agent: str, hours: float = REVIEW_HOURS, now: datetime | None = None) -> bool:
    """True when the agent's newest handoff ended as needs_<agent> within `hours`."""
    root = handoff_dirs(agent)
    try:
        runs = sorted(p for p in root.iterdir() if p.is_dir() and RUN.fullmatch(p.name))
    except OSError:
        return False
    if not runs:
        return False
    try:
        state = json.loads((runs[-1] / "state.json").read_text(encoding="utf-8"))
        finished = datetime.fromisoformat(state.get("finished") or "")
    except (OSError, ValueError):
        return False
    now = now or datetime.now(timezone.utc)
    return state.get("status") == f"needs_{agent}" and (now - finished).total_seconds() < hours * 3600


# -- states ---------------------------------------------------------------------------
def agent_state(agent: str, line: list[dict], live: list[dict], ollama: dict, blocked: bool) -> dict:
    """One agent's helper state: {'state', 'text', 'level'}; level picks the colour."""
    agent = agent.lower()
    if not ollama["up"]:
        return {"state": "offline", "text": "Dushich: offline", "level": "error"}
    mine = [i for i, r in enumerate(line) if r["agent"] == agent]
    if mine:
        place, kind = mine[0], line[mine[0]]["kind"]
        if place > 0:
            return {"state": "queued", "text": f"Dushich: queued #{place + 1}", "level": "wait",
                    "kind": kind, "ahead": place}
        if not ollama["loaded"]:
            return {"state": "loading", "text": "Dushich: loading", "level": "wait", "kind": kind}
        return {"state": "working", "text": f"Dushich: {LABELS[kind]}", "level": "busy", "kind": kind}
    jobs_here = [j for j in live if j["agent"] == agent]
    if jobs_here:  # a job between model calls: running a command, not in Ollama's line
        kind = jobs_here[0]["kind"]
        return {"state": "working", "text": f"Dushich: {LABELS[kind]}", "level": "busy", "kind": kind}
    if blocked:
        return {"state": "needs_review", "text": f"Dushich: needs {agent.capitalize()}", "level": "wait"}
    if line:
        who = NAMES.get(line[0]["agent"], "others")
        return {"state": "busy_other", "text": f"Dushich: with {who}", "level": "idle_busy",
                "with": who, "others": len(line)}
    return {"state": "idle", "text": "Dushich: idle", "level": "idle"}


def ollama_summary(line: list[dict], ollama: dict) -> dict:
    """For the Solo quadrant: Ollama's whole line in a few characters."""
    if not ollama["up"]:
        return {"state": "offline", "text": "GPU: offline", "level": "error"}
    if line:
        queued = len(line) - 1
        return {"state": "working", "text": "GPU: busy" + (f" +{queued} queued" if queued else ""),
                "level": "busy"}
    return {"state": "idle", "text": "GPU: idle", "level": "idle"}


def snapshot() -> dict:
    procs = read_processes()
    ollama = ollama_state()
    line = requests_now(procs) if ollama["up"] else []
    live = jobs(procs)
    states = {a: agent_state(a, line, live, ollama, blocked_handoff(a)) for a in AGENTS}
    return {"ollama": ollama, "line": line, "jobs": live, "agents": states,
            "gpu": ollama_summary(line, ollama)}


def status_line(agent: str) -> dict:
    """The Forge's entry point: the helper line for one quadrant's agent."""
    procs = read_processes()
    ollama = ollama_state()
    line = requests_now(procs) if ollama["up"] else []
    if agent.lower() == "dushich":
        return ollama_summary(line, ollama)
    return agent_state(agent, line, jobs(procs), ollama, blocked_handoff(agent.lower()))


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="dushich-status", description=__doc__.split("\n")[0])
    parser.add_argument("--agent", choices=AGENTS + ("dushich",))
    parser.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        value = status_line(args.agent) if args.agent else snapshot()
    except (OSError, subprocess.SubprocessError) as exc:
        print(f"dushich-status: {exc}")
        return 1
    if args.json:
        print(json.dumps(value))
    elif args.agent:
        print(value["text"])
    else:
        for name, state in value["agents"].items():
            print(f"{name}: {state['text'].split(': ', 1)[1]}")
        print(value["gpu"]["text"] + "".join(
            f"\n  {i + 1}. {r['agent'] or '?'} {r['kind']} ({r['state']}, {r['waited_ms'] // 1000}s, pid {r['pid']})"
            for i, r in enumerate(value["line"])))
    return 0


if __name__ == "__main__":
    sys.exit(main())
