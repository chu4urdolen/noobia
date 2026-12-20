#!/usr/bin/env python3
"""noob-agentctl: a Noob's agent queue and stop controls, for any Linux machine (PLACEMENT.md C12).

  submit            a prompt from stdin, read whole (Principle 11: never cut); prints the job id
  status|result|cancel JOB_ID
  stop|start        the agent worker service (a stop file keeps it stopped across restarts)

Paths and the service come from the environment, so every Noob uses the same code:
NOOB_AGENT_JOBS (queue folder), NOOB_AGENT_STOP (stop file), NOOB_AGENT_SERVICE (service name),
NOOB_INIT (openrc or systemd; found by itself when unset). Lynx's lynx-agentctl sets hers.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from jobqueue import JobQueue, QueueError  # noqa: E402

DEFAULTS = {"jobs": "/var/lib/noobia-agent/jobs", "stop": "/var/lib/noobia-agent/stop",
            "service": "noobia-agent-worker", "init": ""}


def settings(**override) -> dict:
    s = {k: os.environ.get(f"NOOB_AGENT_{k.upper()}", v) for k, v in DEFAULTS.items() if k != "init"}
    s["init"] = os.environ.get("NOOB_INIT", "")
    s.update({k: v for k, v in override.items() if v})
    if not s["init"]:
        s["init"] = "openrc" if Path("/sbin/rc-service").exists() else "systemd"
    return s


def service_argv(s: dict, action: str) -> list[str]:
    if s["init"] == "openrc":
        return ["/sbin/rc-service", s["service"], action]
    return [shutil.which("systemctl") or "/usr/bin/systemctl", action, s["service"]]


def main(argv=None, **override) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("command", choices=("submit", "status", "result", "cancel", "stop", "start"))
    parser.add_argument("job_id", nargs="?")
    args = parser.parse_args(argv)
    s = settings(**override)
    try:
        if args.command in ("stop", "start"):
            if args.job_id:
                parser.error("job ID is not used with stop or start")
            stop = Path(s["stop"])
            stop.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
            if args.command == "stop":
                os.close(os.open(stop, os.O_CREAT | os.O_WRONLY | os.O_NOFOLLOW, 0o600))
            else:
                stop.unlink(missing_ok=True)
            subprocess.run(service_argv(s, args.command), check=True, timeout=60)
            print(json.dumps({"state": "stopped" if args.command == "stop" else "started"}))
            return 0
        queue = JobQueue(Path(s["jobs"]))
        if args.command == "submit":
            if args.job_id:
                parser.error("submit reads a prompt from stdin")
            prompt = sys.stdin.read()                  # whole: a prompt is never shortened
            print(json.dumps({"job_id": queue.create_job(prompt), "status": "pending", "chars": len(prompt)}))
            return 0
        if not args.job_id:
            parser.error("job ID is required")
        if args.command == "status":
            print(json.dumps(queue.status(args.job_id)))
        elif args.command == "cancel":
            print(json.dumps({"cancelled": queue.cancel(args.job_id)}))
        else:
            state = queue.status(args.job_id)
            if state["status"] != "finished":
                raise QueueError("job is not finished")
            path = queue._path(args.job_id, "done")
            if path.is_symlink():
                raise QueueError("invalid result file")
            print(path.read_text().strip())
        return 0
    except (OSError, ValueError, QueueError, subprocess.SubprocessError) as exc:
        print(json.dumps({"error": str(exc)}), file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
