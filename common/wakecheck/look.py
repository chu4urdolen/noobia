"""Runs on a Noob's machine, over SSH on stdin; reads only. sys.argv[1] = base64 JSON config. Prints JSON."""
import base64
import json
import os
import re
import shutil
import subprocess
import sys
import time

cfg = json.loads(base64.b64decode(sys.argv[1]))
problems = []


def out(*args):
    env = {**os.environ, "XDG_RUNTIME_DIR": f"/run/user/{os.getuid()}"}
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=15, env=env)
    except (OSError, subprocess.SubprocessError):
        return None


if cfg.get("processes"):
    commands = []
    for pid in os.listdir("/proc"):
        if pid.isdigit() and int(pid) != os.getpid():
            try:
                commands.append(open(f"/proc/{pid}/cmdline", "rb").read().replace(b"\0", b" ").decode("utf-8", "replace"))
            except OSError:
                pass
    for name, pattern in cfg.get("processes", {}).items():
        if not any(re.search(pattern, c) for c in commands):
            problems.append(f"{name} is not running")

resting = bool(cfg.get("rest") and os.path.exists(cfg["rest"]))
paused = resting or bool(cfg.get("pause") and os.path.exists(cfg["pause"]))
if not os.path.isdir("/run/systemd/system") and cfg.get("user_units"):
    problems.append("the user service manager is unavailable")
if os.path.isdir("/run/systemd/system"):
    if cfg.get("check_failed", True):
        scopes = [("system", ["systemctl"])]
        if cfg.get("user_services"):
            scopes.append(("user", ["systemctl", "--user"]))
        for scope, ctl in scopes:
            r = out(*ctl, "list-units", "--failed", "--plain", "--no-legend", "--no-pager")
            if r is None or r.returncode:
                problems.append(f"the {scope} service manager does not answer")
            else:
                problems += [f"{x.split()[0]} failed" for x in r.stdout.splitlines() if x.strip()]
    for unit in cfg.get("user_units", []):
        r = out("systemctl", "--user", "is-active", unit)
        if r is None or r.stdout.strip() not in ("active", "activating"):
            problems.append(f"{unit} is not active")
    for unit in cfg.get("units", []):
        r = out("systemctl", "is-active", unit)
        if r is None or r.stdout.strip() not in ("active", "activating"):
            problems.append(f"{unit} is not active")

jobs = cfg.get("jobs")
if jobs:
    try:
        # count waiting from the boot at the earliest: messages from before it are only now her turn
        up = float(open("/proc/uptime").read().split()[0])
        old = [e.name for e in os.scandir(jobs) if e.name.endswith(".pending")
               and min(up, time.time() - e.stat().st_mtime) > cfg.get("pending_max_s", 900)]
        if old:
            problems.append(f"{len(old)} messages have waited more than {cfg.get('pending_max_s', 900) // 60} minutes")
    except OSError as exc:
        problems.append(f"the message queue cannot be read ({type(exc).__name__})")

disk = shutil.disk_usage("/")
if disk.free / disk.total < 0.05:
    problems.append(f"the disk is nearly full ({disk.free // 2**20} MB free)")
if any(x.split()[1] == "/" and "ro" in x.split()[3].split(",") for x in open("/proc/mounts")):
    problems.append("the disk is read-only")

print(json.dumps({"boot_id": open("/proc/sys/kernel/random/boot_id").read().strip(),
                  "uptime_s": float(open("/proc/uptime").read().split()[0]), "now": time.time(),
                  **({"paused": paused, "resting": resting} if cfg.get("pause") else {}),
                  "problems": list(dict.fromkeys(problems))}))
