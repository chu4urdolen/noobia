#!/usr/bin/env python3
"""The common tool broker: catalogued root tool calls for an unprivileged agent (LNX-73, HARNESS.md H4b).

A Noob's agent reads words from outside (speech it hears, camera captions,
network findings), so it should not run as root. With the broker:

* the agent runs as an unprivileged user (the worker drops privileges);
* this broker runs as root on a Unix socket only that user's group can reach.
  For each request it checks the caller's uid (SO_PEERCRED), accepts only a
  tool from the root-owned catalogue (no paths, no symlinked scripts), checks
  the arguments against the tool's JSON schema, runs the script with JSON on
  stdin (bounded timeout, no inference keys in the environment), and logs
  tool, uid, ok and duration (never arguments or output).

Protocol: one JSON line in, one JSON line out.
    -> {"tool": "lynx_speech", "args": {"text": "Hello"}, "exclude": ["lynx_codex"]}
    <- {"ok": true, "exit_code": 0, "output": "..."}

    broker.py serve [--socket PATH] [--group NAME] [--allow-uid N ...]

Paths come from the Noob's noob.json: ``tools.dir``, ``agent.broker`` (socket),
``agent.broker_log``, ``agent.broker_group``. Grown from Lynx's lynx-tool-broker
(Gwyn, 2026-11-25, Rose's backlog P1 "Agent privilege isolation").
"""
from __future__ import annotations

import argparse
import grp
import json
import os
from pathlib import Path
import re
import socket
import struct
import subprocess
import sys
import threading
import time

TOOLS = Path(os.environ.get("NOOBIA_AGENT_TOOLS", "/usr/local/share/noobia/agent-tools"))
SOCKET = Path(os.environ.get("NOOBIA_TOOL_BROKER", "/run/noobia-agent/tool-broker.sock"))
LOG = Path(os.environ.get("NOOBIA_TOOL_BROKER_LOG", "/var/log/noobia-tool-broker.jsonl"))
GROUP = "noobia-agent"
NAME = re.compile(r"[a-z][a-z0-9_]{0,63}\Z")
TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool,
         "object": dict, "array": list}


def configure(noob=None) -> None:
    """Take TOOLS, SOCKET, LOG and GROUP from the Noob's noob.json (environment variables still win)."""
    global TOOLS, SOCKET, LOG, GROUP
    if noob is None:
        here = Path(__file__).resolve().parent
        for p in (str(here.parent.parent), str(here.parent)):
            if p not in sys.path:
                sys.path.insert(0, p)
        try:
            from autonomy.noob import Noob
        except ImportError:
            from common.autonomy.noob import Noob  # type: ignore
        noob = Noob.load()
    cfg = noob.config
    agent = cfg.get("agent") or {}
    if (cfg.get("tools") or {}).get("dir") and "NOOBIA_AGENT_TOOLS" not in os.environ:
        TOOLS = Path(cfg["tools"]["dir"])
    if agent.get("broker") and "NOOBIA_TOOL_BROKER" not in os.environ:
        SOCKET = Path(agent["broker"])
    if agent.get("broker_log") and "NOOBIA_TOOL_BROKER_LOG" not in os.environ:
        LOG = Path(agent["broker_log"])
    GROUP = agent.get("broker_group", GROUP)


def manifest(name: str, tools: Path | None = None):
    """(script, meta) for a catalogued tool, or (None, reason)."""
    tools = Path(tools) if tools else TOOLS
    if not isinstance(name, str) or not NAME.fullmatch(name):
        return None, "invalid tool name"
    meta_path, script = tools / f"{name}.json", tools / f"{name}.sh"
    if script.is_symlink() or not script.is_file() or not meta_path.is_file():
        return None, "unknown tool"
    try:
        meta = json.loads(meta_path.read_text())
    except (OSError, ValueError):
        return None, "unreadable tool manifest"
    if not isinstance(meta.get("inputSchema") or meta.get("parameters"), dict):
        return None, "tool has no argument schema"
    return (script, meta), None


def check_args(args, schema: dict) -> str | None:
    """None when the arguments fit the schema, else the reason."""
    if not isinstance(args, dict):
        return "arguments must be an object"
    props = schema.get("properties", {}) or {}
    extra = set(args) - set(props)
    if extra:
        return "unknown argument(s): " + ", ".join(sorted(extra))
    missing = [k for k in schema.get("required", []) if k not in args]
    if missing:
        return "missing argument(s): " + ", ".join(missing)
    for key, value in args.items():
        spec = props.get(key) or {}
        want = TYPES.get(spec.get("type"))
        if want is not None and (not isinstance(value, want) or (want is int and isinstance(value, bool))):
            return f"argument {key} must be {spec.get('type')}"
        if "enum" in spec and value not in spec["enum"]:
            return f"argument {key} must be one of {spec['enum']}"
    return None


def run_tool(request: dict, tools: Path | None = None, run=subprocess.run) -> dict:
    name, args = request.get("tool"), request.get("args", {})
    exclude = set(request.get("exclude") or [])
    if name in exclude:
        return {"ok": False, "error": "Tool not available for this kind of job"}
    entry, why = manifest(name, tools)
    if entry is None:
        return {"ok": False, "error": why}
    script, meta = entry
    why = check_args(args, meta.get("inputSchema") or meta.get("parameters"))
    if why:
        return {"ok": False, "error": why}
    timeout = min(180, max(1, int(meta.get("timeout", 10))))
    env = {k: v for k, v in os.environ.items()
           if "KEY" not in k.upper() and not k.startswith(("OPENAI_", "NOOBIA_INFERENCE_"))}
    try:
        result = run(["/bin/sh", str(script)], input=json.dumps(args), capture_output=True,
                     text=True, timeout=timeout, env=env, check=False)
        return {"ok": result.returncode == 0, "exit_code": result.returncode,
                "output": (result.stdout + result.stderr)[-8000:]}
    except (OSError, subprocess.TimeoutExpired):
        return {"ok": False, "error": "Tool unavailable or timed out"}


def peer_uid(conn: socket.socket) -> int:
    creds = conn.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, struct.calcsize("3i"))
    return struct.unpack("3i", creds)[1]


def log(record: dict, path: Path | None = None) -> None:
    path = path or LOG   # read at call time, so a configured LOG is honoured
    try:
        fd = os.open(path, os.O_WRONLY | os.O_APPEND | os.O_CREAT, 0o600)
        with os.fdopen(fd, "a") as fh:
            fh.write(json.dumps(record, separators=(",", ":")) + "\n")
    except OSError:
        pass


def handle(conn: socket.socket, allowed_uids: set[int], tools: Path | None = None, uid_of=peer_uid) -> None:
    t0 = time.monotonic()
    with conn:
        conn.settimeout(10)
        uid = uid_of(conn)
        data = b""
        while not data.endswith(b"\n"):                  # a Noob may say as much as they like
            try:
                chunk = conn.recv(4096)
            except OSError:
                if uid in allowed_uids:
                    raise
                break
            if not chunk:
                break
            if uid in allowed_uids:
                data += chunk
            else:                                        # a stranger's words are thrown away, for 10 s at most
                data = chunk[-1:]
                if time.monotonic() - t0 > 10:
                    break
        if uid not in allowed_uids:
            answer, name = {"ok": False, "error": "caller not allowed"}, None
        else:
            try:
                request = json.loads(data.decode("utf-8"))
                name = request.get("tool") if isinstance(request, dict) else None
                answer = run_tool(request, tools) if isinstance(request, dict) else \
                    {"ok": False, "error": "request must be an object"}
            except (ValueError, UnicodeDecodeError):
                answer, name = {"ok": False, "error": "request is not JSON"}, None
        conn.settimeout(200)
        conn.sendall((json.dumps(answer) + "\n").encode())
    log({"t": round(time.time(), 3), "uid": uid, "tool": name if isinstance(name, str) else None,
         "ok": answer.get("ok", False), "error": answer.get("error"),
         "ms": int((time.monotonic() - t0) * 1000)})


def call(tool: str, args: dict, exclude=(), path: Path | None = None, timeout: float = 200) -> dict:
    path = path or SOCKET
    """Client side (the agent has its own copy, agent.broker_call)."""
    with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as s:
        s.settimeout(timeout)
        try:
            s.connect(str(path))
            s.sendall((json.dumps({"tool": tool, "args": args, "exclude": sorted(exclude)}) + "\n").encode())
            data = b""
            while not data.endswith(b"\n"):
                chunk = s.recv(65536)
                if not chunk:
                    break
                data += chunk
        except OSError as exc:
            return {"ok": False, "error": f"tool broker unavailable: {type(exc).__name__}"}
    try:
        return json.loads(data.decode("utf-8"))
    except (ValueError, UnicodeDecodeError):
        return {"ok": False, "error": "tool broker answered garbage"}


def serve(path: Path, group: str | None, allowed_uids: set[int], tools: Path | None = None) -> None:
    tools = tools or TOOLS
    path.parent.mkdir(parents=True, exist_ok=True)
    if path.exists() or path.is_symlink():
        path.unlink()
    srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
    old = os.umask(0o177)
    try:
        srv.bind(str(path))
    finally:
        os.umask(old)
    if group:
        os.chown(path, 0, grp.getgrnam(group).gr_gid)
        os.chmod(path, 0o660)
    srv.listen(8)
    print(json.dumps({"event": "broker_ready", "socket": str(path), "allowed_uids": sorted(allowed_uids)}),
          flush=True)
    while True:
        conn, _ = srv.accept()
        threading.Thread(target=handle, args=(conn, allowed_uids, tools), daemon=True).start()


def validate_args(schema: dict, args) -> str | None:
    """check_args with the (schema, args) order of the earlier common broker."""
    return check_args(args, schema)


class ToolBroker:
    """The earlier common broker's class interface, on this broker's functions."""

    def __init__(self, tool_dir, socket_path, log_path=None, allow_uids=None, group=None):
        self.tools, self.socket = Path(tool_dir), Path(socket_path)
        self.log_path = Path(log_path) if log_path else None
        self.allow = set(allow_uids or {0})
        self.group = group

    def serve_forever(self) -> None:
        global LOG
        if self.log_path:
            LOG = self.log_path
        serve(self.socket, self.group, self.allow, self.tools)


def main(argv=None) -> int:
    configure()
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    s = sub.add_parser("serve")
    s.add_argument("--socket", type=Path, default=SOCKET)
    s.add_argument("--group", default=GROUP)
    s.add_argument("--allow-uid", type=int, action="append", default=[])
    args = ap.parse_args(argv)
    allowed = set(args.allow_uid) or {0}
    if args.group:
        try:
            g = grp.getgrnam(args.group)
            import pwd
            allowed |= {p.pw_uid for p in pwd.getpwall() if p.pw_gid == g.gr_gid or p.pw_name in g.gr_mem}
        except KeyError:
            print(json.dumps({"event": "broker_failed", "error": f"group {args.group} missing"}), flush=True)
            return 2
    serve(args.socket, args.group, allowed)
    return 0


if __name__ == "__main__":
    sys.exit(main())
