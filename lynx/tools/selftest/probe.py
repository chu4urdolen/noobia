#!/usr/bin/env python3
"""Lynx self-test probe: runs ON Lynx (piped over SSH), reads state, prints one JSON object.

Read-only. It never writes, restarts, or signals anything, and never reads
private text: the private databases are only opened read-only for
`PRAGMA quick_check` and row counts. Python standard library only (BusyBox
Alpine). The judging happens on Nexus in lynx_selftest.py.
"""

import glob
import json
import os
import sys
import re
import sqlite3
import subprocess
import time

NOW = time.time()
SERVICES = ("lynx-senses", "noobia-autonomyd", "lynx-agent-worker", "lynx-charge-guard",
            "lynx-health", "lynx-battery-reserve", "lynx-solitude", "lynx-inspiration",
            "lynx-wifi", "lynx-noobd", "lynx-mixer", "lynx-display", "lynx-live-contacts")
GUARD_DISABLE_FLAG = "/etc/lynx/power-thermal-guard.disable"
PRIVATE_DBS = {
    "memory": "/var/lib/noobia/memory/memory.db",
    "notes": "/var/lib/noobia/memory/notes.db",
    "journal": "/var/lib/noobia/memory/journal.sqlite3",
    "events": "/var/lib/noobia/autonomy/events.db",
    "reflexes": "/var/lib/noobia/reflex/reflexes.db",
}
JOBS = "/var/lib/lynx-agent/jobs"
# Things Lynx does outwardly: each file changes when she speaks, writes, plays, or says hello.
OUTWARD = {
    "thought": "/var/lib/noobia/lynx_thought.txt",
    "forge_say": "/var/lib/noobia/forge-talk/results",
    "music": "/var/lib/noobia/music/music_box.db",
    "initiative": "/run/lynx/initiative.json",
}


def read(path, limit=400):
    try:
        with open(path, encoding="utf-8", errors="replace") as f:
            return f.read(limit).strip()
    except OSError:
        return None


def mtime(path):
    try:
        if os.path.isdir(path):
            stamps = [os.path.getmtime(p) for p in glob.glob(os.path.join(path, "*"))]
            return max(stamps) if stamps else os.path.getmtime(path)
        newest = os.path.getmtime(path)
        for side in (path + "-wal",):
            if os.path.exists(side):
                newest = max(newest, os.path.getmtime(side))
        return newest
    except OSError:
        return None


def services():
    """State of each watched service from `rc-status -f ini` (rc-service status is silent for some)."""
    states = {}
    try:
        out = subprocess.run(["rc-status", "-f", "ini", "--all"], capture_output=True, text=True, timeout=10).stdout
        for line in out.splitlines():
            if "=" in line:
                name, state = line.split("=", 1)
                states.setdefault(name.strip(), state.strip().split()[0] if state.strip() else "unknown")
    except Exception as exc:
        return {name: f"error {type(exc).__name__}" for name in SERVICES}
    return {name: states.get(name, "absent") for name in SERVICES}


def battery():
    """Lynx's fuel gauge snapshot (key=value), as the charge guard writes it."""
    values = dict(line.split("=", 1) for line in (read("/run/lynx/battery-last", 2000) or "").splitlines()
                  if "=" in line)
    def num(key, scale=1.0):
        try:
            return round(float(values[key]) * scale, 1)
        except (KeyError, ValueError):
            return None
    return {"capacity": num("capacity_percent"), "current_ma": num("gauge_current_ma_signed"),
            "temp_c": num("temperature_millidegrees_celsius", 0.001)}


def db_health(path):
    if not os.path.exists(path):
        return {"present": False}
    try:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        check = db.execute("PRAGMA quick_check").fetchone()[0]
        tables = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")]
        db.close()
        return {"present": True, "check": check, "tables": len(tables)}
    except sqlite3.Error as exc:
        return {"present": True, "check": f"error: {exc}"[:200]}


def queue():
    out = {"pending": 0, "running": 0, "done": 0, "oldest_waiting_s": None,
           "replies_quarantined": 0}
    try:
        names = os.listdir(JOBS)
    except OSError:
        return {"error": "no job directory"}
    for name in names:
        kind = name.rsplit(".", 1)[-1]
        if kind in out:
            out[kind] += 1
        if name.endswith(".reply.dead"):
            out["replies_quarantined"] += 1
        if kind in ("pending", "running"):
            age = NOW - (mtime(os.path.join(JOBS, name)) or NOW)
            out["oldest_waiting_s"] = max(out["oldest_waiting_s"] or 0, round(age))
    return out


REFLEX_WINDOW_S = 24 * 3600   # judge recent runs, not all-time totals (Gwyn 2026-12-05)


def reflexes():
    path = PRIVATE_DBS["reflexes"]
    if not os.path.exists(path):
        return {"present": False}
    try:
        db = sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)
        rules = db.execute("SELECT count(*), sum(enabled) FROM reflexes").fetchone()
        runs = db.execute("SELECT count(*), max(executed_at) FROM reflex_executions").fetchone()
        recent = db.execute("SELECT count(*), sum(exit_code != 0) FROM reflex_executions WHERE executed_at >= ?",
                            (NOW - REFLEX_WINDOW_S,)).fetchone()
        db.close()
        return {"present": True, "rules": rules[0], "enabled": rules[1] or 0, "executions": runs[0],
                "last_run_ago_s": round(NOW - runs[1]) if runs[1] else None,
                "recent_runs": recent[0], "failed": recent[1] or 0, "window_h": REFLEX_WINDOW_S // 3600}
    except sqlite3.Error as exc:
        return {"present": True, "error": str(exc)[:200]}


def json_file(path):
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


SENSES_LOG = "/var/log/lynx-senses.log"
SENSE_LINE = re.compile(r"^(?:optional )?sense ([a-z_]+): (.*)$")


def sense_errors(offset: int) -> dict:
    """Per-sense failure lines in the senses log since `offset` (the size the previous run saw).

    The loop logs only failures, without timestamps, so recency comes from the offset. Read-only;
    at most the last 512 KB; a shrunk log (rotated) is read from its start."""
    try:
        size = os.path.getsize(SENSES_LOG)
    except OSError as exc:
        return {"error": f"{type(exc).__name__}"}
    start = offset if 0 <= offset <= size else (0 if offset > size else max(0, size - 200_000))
    start = max(start, size - 512_000)
    errors = {}
    with open(SENSES_LOG, "rb") as f:
        f.seek(start)
        for raw in f.read(size - start).decode("utf-8", "replace").splitlines():
            m = SENSE_LINE.match(raw)
            if m:
                e = errors.setdefault(m.group(1), {"count": 0})
                e["count"] += 1
                e["last"] = m.group(2)[:160]
    return {"size": size, "from": start, "errors": errors}


AGENT_AUDIT = "/var/log/lynx-agent.jsonl"
MEMORY_DB = "/var/lib/noobia/memory/memory.db"


def behaviour() -> dict:
    """What she did on her own: tool names and success flags from her agent audit log, plus the shape
    (never the content) of her conversation memory. The audit log holds no prompts or arguments."""
    out = {}
    try:
        size = os.path.getsize(AGENT_AUDIT)
        with open(AGENT_AUDIT, "rb") as f:
            f.seek(max(0, size - 1_500_000))
            lines = f.read().decode("utf-8", "replace").splitlines()[1:]
        events = []
        for raw in lines:
            try:
                e = json.loads(raw)
            except ValueError:
                continue
            if isinstance(e, dict) and isinstance(e.get("time"), (int, float)) and e["time"] >= NOW - 6 * 3600:
                events.append(e)
        tools = [e for e in events if e.get("event") == "tool"]
        hour = [e for e in tools if e["time"] >= NOW - 3600]
        per = {}
        for e in hour:
            d = per.setdefault(str(e.get("name")), {"calls": 0, "fails": 0, "burst10": 0})
            d["calls"] += 1
            d["fails"] += 0 if e.get("ok") else 1
        for name, d in per.items():
            times = [e["time"] for e in hour if str(e.get("name")) == name]
            j = 0
            for i, t in enumerate(times):
                while times[j] < t - 600:
                    j += 1
                d["burst10"] = max(d["burst10"], i - j + 1)
        six = {}
        for e in tools:
            d = six.setdefault(str(e.get("name")), [0, 0])
            d[0] += 1
            d[1] += 0 if e.get("ok") else 1
        out.update(hour=per, six_hours=six,
                   thoughts_hour=sum(1 for e in events if e.get("event") == "backend" and e["time"] >= NOW - 3600),
                   thoughts_six_hours=sum(1 for e in events if e.get("event") == "backend"))
    except OSError as exc:
        out["audit_error"] = type(exc).__name__
    try:
        db = sqlite3.connect(f"file:{MEMORY_DB}?mode=ro", uri=True, timeout=5)
        row = db.execute("SELECT value, updated_at FROM conversation WHERE key = 'agent'").fetchone()
        db.close()
        if row:
            c = json.loads(row[0])
            out["conversation"] = {"turns": len(c.get("turns") or []), "summary_chars": len(c.get("summary") or ""),
                                   "compactions": c.get("compactions"), "updated_ago_s": round(NOW - row[1])}
    except (sqlite3.Error, ValueError, TypeError) as exc:
        out["conversation_error"] = type(exc).__name__
    return out


BOOT_PINNED = ("/sbin/openrc-init", "/lib/ld-musl-aarch64.so.1", "/etc/init.d/lynx-health")


def boot_hashes() -> dict:
    """SHA-256 of the files the boot hand-off checks (read-only; three small files)."""
    import hashlib
    out = {}
    for path in BOOT_PINNED:
        try:
            with open(path, "rb") as f:
                out[path] = hashlib.sha256(f.read()).hexdigest()
        except OSError as exc:
            out[path] = "missing: " + type(exc).__name__
    return out


def boot_gate() -> dict:
    """The functional boot gate (V55, no hash pins): what the hand-off needs to work."""
    gate = {}
    for path, need_x in (("/sbin/openrc-init", True), ("/etc/init.d/lynx-health", True), ("/lib/ld-musl-aarch64.so.1", False)):
        ok = os.path.isfile(path) and (not need_x or os.access(path, os.X_OK))
        gate[path] = "ok" if ok else ("missing" if not os.path.exists(path) else "not executable")
    if gate["/etc/init.d/lynx-health"] == "ok":
        try:
            if subprocess.run(["sh", "-n", "/etc/init.d/lynx-health"], capture_output=True, timeout=10).returncode:
                gate["/etc/init.d/lynx-health"] = "does not parse"
        except (OSError, subprocess.TimeoutExpired):
            gate["/etc/init.d/lynx-health"] = "sh -n failed to run"
    link = "/etc/runlevels/default/lynx-health"
    gate[link] = "ok" if os.path.lexists(link) else "missing"
    return gate


def guard_policy() -> dict:
    """Run the boot image's own guards.conf parser (sent by Nexus) on the live file. Read-only."""
    text = globals().get("GUARD_POLICY_SH")
    if not text:
        return {}
    root = os.environ.get("LYNX_POLICY_ROOT", "")   # tests only; on Lynx the live root is /
    script = "LYNX_GUARD_POLICY_MARKER=\n" + text.replace("/run/lynx/persistent-alpine", root) + (
        '\nlynx_guard_policy; rc=$?; echo "rc=$rc battery=$guard_battery_stop thermal=$guard_thermal_stop"\n')
    try:
        env = dict(os.environ, LYNX_GUARD_POLICY_MARKER="")   # never write the boot marker
        out = subprocess.run(["sh", "-c", script], capture_output=True, text=True, timeout=10, env=env).stdout
    except (OSError, subprocess.TimeoutExpired) as exc:
        return {"error": type(exc).__name__}
    m = re.search(r"rc=(\d+) battery=(\d*) thermal=(\d*)", out)
    return {"rc": int(m.group(1)), "battery": m.group(2), "thermal": m.group(3)} if m else {"error": "no result"}


def network():
    addrs = subprocess.run(["ip", "-4", "-o", "addr", "show", "wlan0"], capture_output=True, text=True, timeout=5).stdout
    return {"carrier": read("/sys/class/net/wlan0/carrier"), "ipv4": "inet " in addrs}


def main():
    ages = {k: (max(0, round(NOW - t)) if t else None) for k, t in ((k, mtime(p)) for k, p in OUTWARD.items())}
    cooling = "/run/lynx/thermal-cooling-watch"
    print(json.dumps({
        "probe": 1,
        "at": round(NOW),
        "boot_id": read("/proc/sys/kernel/random/boot_id"),
        "uptime_s": round(float((read("/proc/uptime") or "0").split()[0])),
        "power_mode": read("/var/lib/noobia/power-mode"),
        "kill_switch": os.path.exists("/var/lib/noobia/autonomy.disable"),
        "battery": battery(),
        "services": services(),
        "queue": queue(),
        "dbs": {name: db_health(path) for name, path in PRIVATE_DBS.items()},
        "reflexes": reflexes(),
        "network": network(),
        "boot_hashes": boot_hashes(),
        "boot_gate": boot_gate(),
        "guard_policy": guard_policy(),
        "behaviour": behaviour(),
        "sense_errors": sense_errors(int(sys.argv[1]) if len(sys.argv) > 1 and sys.argv[1].lstrip("-").isdigit() else -1),
        "guard_disable_flag_present": os.path.exists(GUARD_DISABLE_FLAG),
        "cooling_blocked": {os.path.basename(p)[:-8]: read(p) for p in sorted(glob.glob(cooling + "/*.blocked"))},
        "thermal_mc": max((int(v) for v in (read(p) for p in glob.glob("/sys/class/thermal/thermal_zone*/temp"))
                           if v and v.lstrip("-").isdigit()), default=None),
        "last_sense_ago_s": (max(0, round(NOW - mtime(PRIVATE_DBS["events"]))) if mtime(PRIVATE_DBS["events"]) else None),
        "outward_ago_s": ages,
        "solitude": json_file("/run/lynx/solitude.json"),
        "initiative": json_file("/run/lynx/initiative.json"),
    }, sort_keys=True))


if __name__ == "__main__":
    main()
