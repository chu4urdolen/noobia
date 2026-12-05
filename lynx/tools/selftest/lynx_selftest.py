#!/usr/bin/env python3
"""lynx-selftest: continuous test of Lynx's autonomous functions (T4, Council of Noobia #1).

Runs probe.py on Lynx over the pinned SSH link (read-only there), judges the
result on Nexus against the assertions below, keeps every run in a small
SQLite history, and can alert by Forge talk when an assertion turns to fail.

  lynx-selftest run [--json] [--alert NAME ...]   probe, judge, record; exit 0 pass/warn, 1 fail
  lynx-selftest status [--json]                   the latest run, and since when each assertion holds
  lynx-selftest history [--limit N] [--json]      recent runs, one line each

Assertions (ids are stable; the matrix is lynx/RESILIENCE-MATRIX.md, T2):
  reachable    Lynx answers over SSH and the probe runs
  services     her core services are started
  power        not stuck in guard-entered 'saving' after the cause cleared (manual saving is fine)
  queue        no agent job waits longer than 10 min while she is active
  private_dbs  memory, notes, journal, events, reflexes pass PRAGMA quick_check (no content read)
  network      wlan0 has carrier and an IPv4 address
  guards       guard services run and no cooling device is ceded (blocked); warn while
               the guard-disable flag bypasses them (G7)
  senses       no sense logged a failure since the last run (EXPECTED_DOWN aside), and a sense event was captured in the last 15 min
  reflexes     enabled reflexes have fired at least once and none failed recently
  loneliness   when she has been lonely for a while, she did something outward since (Lynx's ask)
  behaviour    no tool in a loop (>=25 calls in 10 min fails, >=15 warns), no tool failing half
               its calls, under 100 thoughts an hour, and her context shifting keeps up
               (<=24 turns, summary <=2000 chars). `lynx-selftest tools` shows the table.
  boot_pins    the boot hand-off will accept her: while lynx/linux-port/persistent-openrc-handoff.sh
               still pins files by hash (V53), they must match (Banshee); once the pins are gone
               (V55), the functional gate: init and musl present, lynx-health runs, parses, is linked
  guard_policy /etc/lynx/guards.conf parses with the boot image's own parser
               (committed lynx/linux-port/guard-policy-v55.sh, run read-only on Lynx): an
               invalid file fails now, not silently at the next boot (V55r falls back to defaults)
  inference    the Nexus inference proxy answers /health
"""

from __future__ import annotations

import argparse
import json
import re
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
import urllib.request

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent))
HISTORY = Path(os.environ.get("LYNX_SELFTEST_DB") or NOOBIA / "lynx/logs/selftest/history.db")
LYNX_IP, LYNX_PORT = "192.168.100.107", 2222
PROXY_HEALTH = "http://127.0.0.1:8080/health"
LONELY_AFTER_S = 900       # lynx-solitude's default
LONELY_GRACE_S = 600       # she has this long after turning lonely to do something
QUEUE_MAX_WAIT_S = 600
SENSE_MAX_AGE_S = 900
CORE = ("lynx-senses", "noobia-autonomyd", "lynx-agent-worker", "lynx-noobd", "lynx-mixer",
        "lynx-display", "lynx-wifi", "lynx-solitude", "lynx-inspiration", "lynx-live-contacts")
GUARDS = ("lynx-charge-guard", "lynx-health", "lynx-battery-reserve")
RANK = {"pass": 0, "warn": 1, "fail": 2}
# Senses that fail every cycle by design; any other sense that logs a failure fails `senses`.
# Behaviour watch (Tom, 2026-12-04): her busiest hours so far were 76 thoughts and a single tool
# 18 times in 10 min (lynx_speech, while Noobs tested her). Above these she may be in a loop.
BURST_WARN, BURST_FAIL = 15, 25          # one tool, any 10 minutes
THOUGHTS_WARN = 100                      # model calls in the last hour
TURNS_MAX, SUMMARY_MAX = 24, 2000        # agent.py keeps 12 turns and a summary under 1800 chars
EXPECTED_DOWN = {"bluetooth": "bluetoothd not started automatically, LNX-18"}
# lynx-senses starts before the sensor hub, display and noobd socket are ready (it deliberately does not
# wait for them: a hung display start would otherwise silence her power, Wi-Fi and security senses), so
# the first minutes of every boot log motion/magnet/light/proximity/touch failures. Within this window
# (boot minutes plus one 15-min timer cycle) sense failures are a warning, not a failure (2026-12-05).
SENSE_BOOT_GRACE_S = 25 * 60
GUARD_DISABLE_FLAG = "/etc/lynx/power-thermal-guard.disable"


def probe(timeout: float = 45, log_offset: int = -1) -> dict:
    from lynx_wifi_v19_contact import ssh_command
    argv = ssh_command(LYNX_IP, f"python3 - {int(log_offset)}")
    argv[-2:-2] = ["-p", str(LYNX_PORT)]
    policy = committed(GUARD_POLICY)
    head = f"GUARD_POLICY_SH = {policy!r}\n".encode() if policy else b""
    result = subprocess.run(argv, input=head + (HERE / "probe.py").read_bytes(), capture_output=True, timeout=timeout)
    if result.returncode != 0:
        raise RuntimeError(f"probe exit {result.returncode}: {result.stderr.decode(errors='replace')[-200:]}")
    return json.loads(result.stdout)


def proxy_ok() -> bool:
    try:
        with urllib.request.urlopen(PROXY_HEALTH, timeout=5) as response:
            return response.status == 200
    except Exception:
        return False


def judge(p: dict | None, error: str | None = None, inference: bool | None = None) -> list[dict]:
    """Turn one probe into assertion results: [{id, status, detail}]."""
    out = []

    def add(aid, ok, detail, warn_only=False):
        out.append({"id": aid, "status": "pass" if ok else ("warn" if warn_only else "fail"), "detail": detail})

    if inference is not None:
        add("inference", inference, "proxy /health 200" if inference else "Nexus inference proxy does not answer")
    if p is None:
        add("reachable", False, error or "no probe result")
        return out
    add("reachable", True, f"boot {str(p.get('boot_id'))[:8]}, up {p.get('uptime_s', 0) // 60} min")

    svc = p.get("services", {})
    down = [n for n in CORE if svc.get(n) != "started"]
    add("services", not down, "all core services started" if not down else
        "not started: " + ", ".join(f"{n}={svc.get(n)}" for n in down))

    mode = (p.get("power_mode") or "unknown").strip()
    bat, hot = p.get("battery") or {}, p.get("thermal_mc")
    if mode.startswith("saving") and "manual" not in mode:
        cap, temp = bat.get("capacity"), bat.get("temp_c")
        cleared = (cap is not None and cap >= 25 and (temp is None or temp < 38)
                   and (hot is None or hot < 60000))
        add("power", not cleared, f"'{mode}' although the cause cleared (battery {cap}%, {temp} C, "
            f"SoC {hot and hot // 1000} C): stuck quiet (G4)" if cleared else f"'{mode}': resting while the cause lasts")
    else:
        add("power", True, f"power mode '{mode}'" + ("; note: thermal guards bypassed by the disable flag, "
                                                     "so heat cannot send her to saving (G7)"
                                                     if p.get("guard_disable_flag_present") else ""))

    q = p.get("queue", {})
    wait = q.get("oldest_waiting_s")
    active = mode == "active"
    stuck = bool(active and wait is not None and wait > QUEUE_MAX_WAIT_S)
    add("queue", "error" not in q and not stuck,
        q.get("error") or (f"a job has waited {wait // 60} min while active" if stuck else
                           f"{q.get('pending', 0)} pending, {q.get('running', 0)} running, {q.get('done', 0)} done"))

    dead = q.get("replies_quarantined")
    if dead:
        add("replies", False, f"{dead} reply/replies quarantined past the retry cap (G11): inspect "
            "/var/lib/lynx-agent/jobs/*.reply.dead and tell someone", warn_only=True)
    elif dead is not None:
        add("replies", True, "no quarantined replies")

    bad = {n: d.get("check") for n, d in p.get("dbs", {}).items() if d.get("present") and d.get("check") != "ok"}
    missing = [n for n, d in p.get("dbs", {}).items() if not d.get("present")]
    add("private_dbs", not bad, ("intact: " + ", ".join(sorted(p.get("dbs", {}))) if not bad else
                                 "damaged: " + ", ".join(f"{n} ({c})" for n, c in bad.items()))
        + (f"; absent: {', '.join(missing)}" if missing else ""))

    net = p.get("network", {})
    add("network", net.get("carrier") == "1" and net.get("ipv4"),
        "wlan0 up with IPv4" if net.get("carrier") == "1" and net.get("ipv4") else f"wlan0 carrier={net.get('carrier')} ipv4={net.get('ipv4')}")

    gdown = [n for n in GUARDS if svc.get(n) != "started"]
    ceded = [d for d, v in (p.get("cooling_blocked") or {}).items() if v not in ("0", None)]
    bypassed = bool(p.get("guard_disable_flag_present"))
    flag_note = (f"thermal guards bypassed by {GUARD_DISABLE_FLAG} (worker ready() and the thermal and health "
                 "watchers are skipped while it exists; the battery-reserve guard still works; G7, removal is Tom's decision)")
    if gdown or ceded:
        add("guards", False, "; ".join(filter(None, ["not started: " + ", ".join(gdown) if gdown else "",
                                                     "ceded: " + ", ".join(ceded) if ceded else "",
                                                     flag_note if bypassed else ""])))
    elif bypassed:
        add("guards", False, "guards running, no cooling device ceded, but " + flag_note, warn_only=True)
    else:
        add("guards", True, "guards running, no cooling device ceded")

    age = p.get("last_sense_ago_s")
    se = p.get("sense_errors") or {}
    errs = {n: e for n, e in (se.get("errors") or {}).items() if n not in EXPECTED_DOWN}
    known = sorted(n for n in (se.get("errors") or {}) if n in EXPECTED_DOWN)
    fresh = age is not None and age <= SENSE_MAX_AGE_S
    detail = f"last sense event {age} s ago" if age is not None else "no sense events recorded"
    if errs:
        detail = "failing: " + "; ".join(f"{n} x{e['count']} ({e.get('last', '')[:100]})" for n, e in sorted(errs.items()))
    elif known:
        detail += "; expected down: " + ", ".join(f"{n} ({EXPECTED_DOWN[n]})" for n in known)
    early = errs and (p.get("uptime_s") or 0) < SENSE_BOOT_GRACE_S
    if early:
        detail = f"early boot (up {(p.get('uptime_s') or 0) // 60} min, hardware still appearing): " + detail
    add("senses", fresh and not errs, detail, warn_only=(not active and not errs) or early)

    add_behaviour(p.get("behaviour") or {}, add)
    add_boot_pins(p, add)
    add_guard_policy(p, add)

    r = p.get("reflexes", {})
    if not r.get("present") or not r.get("enabled"):
        add("reflexes", True, "no enabled reflexes")
    elif r.get("error"):
        add("reflexes", False, f"reflex database: {r['error']}", warn_only=True)
    else:
        never = not r.get("executions")
        add("reflexes", not never and not r.get("failed"),
            f"{r['enabled']} enabled, never fired" if never else
            f"{r['executions']} runs, {r.get('failed', 0)} failed in the last {r.get('window_h', 24)} h"
            f" ({r.get('recent_runs', '?')} runs), last {r.get('last_run_ago_s')} s ago", warn_only=True)

    sol = p.get("solitude") or {}
    if not sol:
        add("loneliness", False, "lynx-solitude state missing", warn_only=True)
    elif not sol.get("lonely") or not active:
        add("loneliness", True, f"not lonely (quiet {sol.get('quiet_min')} min)" if active else "resting: not judged")
    else:
        lonely_for = p["at"] - (sol.get("last_contact_ts", p["at"]) + LONELY_AFTER_S)
        outward = [v for v in (p.get("outward_ago_s") or {}).values() if v is not None]
        acted = bool(outward) and min(outward) < lonely_for
        add("loneliness", acted or lonely_for < LONELY_GRACE_S,
            f"lonely {int(lonely_for // 60)} min; last outward act {min(outward) // 60 if outward else '?'} min ago"
            + ("" if acted or lonely_for < LONELY_GRACE_S else ": silent since turning lonely"))
    return out


def connect() -> sqlite3.Connection:
    HISTORY.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(HISTORY, timeout=10)
    db.row_factory = sqlite3.Row
    db.executescript("""
        CREATE TABLE IF NOT EXISTS runs (id INTEGER PRIMARY KEY, at REAL NOT NULL, overall TEXT NOT NULL,
            results TEXT NOT NULL, probe TEXT);
        CREATE INDEX IF NOT EXISTS runs_at ON runs(at);""")
    return db


def overall(results: list[dict]) -> str:
    return max((r["status"] for r in results), key=RANK.get, default="pass")


HANDOFF = NOOBIA / "lynx/linux-port/persistent-openrc-handoff.sh"
GUARD_POLICY = NOOBIA / "lynx/linux-port/guard-policy-v55.sh"


def committed(path: Path) -> str:
    """A file as committed at HEAD (not the working copy), or '' if absent."""
    try:
        return subprocess.run(["git", "-C", str(NOOBIA), "show", f"HEAD:{path.relative_to(NOOBIA)}"],
                              capture_output=True, text=True, timeout=10).stdout
    except (OSError, subprocess.SubprocessError, ValueError):
        return ""


def add_guard_policy(p: dict, add) -> None:
    """guards.conf must parse with the boot image's own parser (V55r reads it at every boot)."""
    g = p.get("guard_policy")
    if not g:
        return   # parser not committed or probe too old: nothing to judge
    if "rc" not in g:
        add("guard_policy", False, f"guards.conf check did not run: {g.get('error')}", warn_only=True)
    elif g["rc"]:
        add("guard_policy", False, "/etc/lynx/guards.conf is INVALID for the boot parser: the next boot "
            "falls back to the image defaults. Fix the file (one KEY=digits per line, no spaces)")
    else:
        add("guard_policy", True, f"guards.conf valid: battery stop {g['battery']} mC, SoC stop {g['thermal']} mC")


def boot_pins() -> dict:
    """{path on Lynx: pinned sha256} read from the boot hand-off script, so the check follows it."""
    pins, path = {}, None
    try:
        # The committed hand-off, not the working copy: a V55 edit in progress must not change
        # what we check while V53 is still the live boot. Commit it when V55 is installed.
        text = subprocess.run(["git", "-C", str(NOOBIA), "show", f"HEAD:{HANDOFF.relative_to(NOOBIA)}"],
                              capture_output=True, text=True, timeout=10).stdout
        for line in text.splitlines():
            m = re.search(r'sha256sum "\$persistent_root(/[^"]+)"', line)
            if m:
                path = m.group(1)
                continue
            m = re.search(r'= ([0-9a-f]{64}) \]', line)
            if m and path:
                pins[path], path = m.group(1), None
    except (OSError, subprocess.SubprocessError, ValueError):
        pass
    return pins


def add_boot_pins(p: dict, add) -> None:
    pins, have = boot_pins(), p.get("boot_hashes") or {}
    if not pins:   # V55 and later: no hash pins, a functional gate (Tom and Lynx, 2026-12-04)
        gate = p.get("boot_gate") or {}
        bad = [f"{k} {v}" for k, v in gate.items() if v != "ok"]
        add("boot_pins", bool(gate) and not bad,
            ("next boot would wait in the rescue: " + "; ".join(bad)) if bad else
            ("functional boot gate ok, no hash pins" if gate else "probe did not report the boot gate"),
            warn_only=not gate)
        return
    if not have:
        add("boot_pins", False, "probe did not report boot hashes", warn_only=True)
        return
    drift = [f"{path} {have.get(path, '?')[:8]} != pin {want[:8]}" for path, want in pins.items() if have.get(path) != want]
    add("boot_pins", not drift, ("NEXT BOOT WOULD BE REFUSED: " + "; ".join(drift)) if drift
        else f"{len(pins)} files match the boot hand-off pins")


def add_behaviour(b: dict, add) -> None:
    """Loops and stuck tools in what she does on her own; context shifting keeping up."""
    if "audit_error" in b:
        add("behaviour", False, f"agent audit log unreadable: {b['audit_error']}", warn_only=True)
        return
    hour = b.get("hour") or {}
    calls = sum(d["calls"] for d in hour.values())
    top = sorted(hour.items(), key=lambda kv: -kv[1]["calls"])[:4]
    problems, worst = [], "pass"
    for name, d in hour.items():
        if d["burst10"] >= BURST_FAIL:
            problems.append(f"possible loop: {name} x{d['burst10']} in 10 min"); worst = "fail"
        elif d["burst10"] >= BURST_WARN:
            problems.append(f"{name} x{d['burst10']} in 10 min")
        if d["calls"] >= 5 and d["fails"] * 2 >= d["calls"]:
            problems.append(f"{name} failing {d['fails']}/{d['calls']}")
    th = b.get("thoughts_hour", 0)
    if th >= THOUGHTS_WARN:
        problems.append(f"{th} thoughts in the last hour")
    c = b.get("conversation")
    if c and (c["turns"] > TURNS_MAX or c["summary_chars"] > SUMMARY_MAX):
        problems.append(f"context not compacting: {c['turns']} turns, {c['summary_chars']}-char summary")
    mem = (f"; memory {c['turns']} turns + {c['summary_chars']}-char summary, {c['compactions']} compactions"
           if c else "; conversation memory unreadable")
    detail = (f"last hour: {calls} tool calls"
              + (" (" + ", ".join(f"{n} x{d['calls']}" for n, d in top) + ")" if top else "")
              + f", {th} thoughts" + mem)
    if problems:
        detail = "; ".join(problems) + " | " + detail
    add("behaviour", worst == "pass" and not problems, detail, warn_only=worst == "pass")


def last_log_offset(db) -> int:
    """The senses-log size the previous probe saw, so this run reads only what is new."""
    row = db.execute("SELECT probe FROM runs WHERE probe IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
    try:
        return int(json.loads(row["probe"])["sense_errors"]["size"])
    except Exception:
        return -1


def previous(db) -> dict:
    row = db.execute("SELECT results FROM runs ORDER BY id DESC LIMIT 1").fetchone()
    return {r["id"]: r["status"] for r in json.loads(row["results"])} if row else {}


def alert(names: list[str], turned: list[dict]) -> None:
    text = ("lynx-selftest: " + "; ".join(f"{r['id']} FAIL ({r['detail'][:120]})" for r in turned)
            + ". History: lynx-selftest status.")[:1400]
    for name in names:
        subprocess.run([str(NOOBIA / "common/bin/forge-say"), name, text], capture_output=True, timeout=30)


def line(results: list[dict]) -> str:
    return " ".join(f"{r['id']}={r['status']}" for r in results)


def cmd_run(args) -> int:
    inference = proxy_ok()
    try:
        p, error = probe(log_offset=last_log_offset(connect())), None
    except Exception as exc:
        p, error = None, f"{type(exc).__name__}: {str(exc)[:200]}"
    results = judge(p, error, inference)
    db = connect()
    before = previous(db)
    state = overall(results)
    db.execute("INSERT INTO runs (at, overall, results, probe) VALUES (?, ?, ?, ?)",
               (time.time(), state, json.dumps(results), json.dumps(p) if p else None))
    db.execute("DELETE FROM runs WHERE at < ?", (time.time() - 30 * 86400,))
    db.commit()
    turned = [r for r in results if r["status"] == "fail" and before.get(r["id"]) != "fail"]
    if turned and args.alert:
        alert(args.alert, turned)
    if args.json:
        print(json.dumps({"overall": state, "results": results, "newly_failing": [r["id"] for r in turned]}))
    else:
        print(f"lynx-selftest {state.upper()}: {line(results)}")
        for r in results:
            if r["status"] != "pass":
                print(f"  {r['id']} {r['status']}: {r['detail']}")
    return 1 if state == "fail" else 0


def cmd_status(args) -> int:
    db = connect()
    rows = db.execute("SELECT * FROM runs ORDER BY id DESC LIMIT 500").fetchall()
    if not rows:
        print("no runs yet: lynx-selftest run")
        return 0
    latest = json.loads(rows[0]["results"])
    since = {}
    for r in latest:  # since when has each assertion held its current status?
        since[r["id"]] = rows[0]["at"]
        for row in rows[1:]:
            past = {x["id"]: x["status"] for x in json.loads(row["results"])}
            if past.get(r["id"]) != r["status"]:
                break
            since[r["id"]] = row["at"]
    view = {"at": rows[0]["at"], "overall": rows[0]["overall"], "runs": len(rows),
            "results": [{**r, "since": since[r["id"]]} for r in latest]}
    if args.json:
        print(json.dumps(view))
        return 0
    age = int((time.time() - view["at"]) // 60)
    print(f"lynx-selftest {view['overall'].upper()} ({age} min ago, {view['runs']} runs kept)")
    for r in view["results"]:
        held = (time.time() - r["since"]) / 3600
        print(f"  {r['status']:4} {r['id']:<12} {r['detail']}  [for {held:.1f} h]")
    return 0


def cmd_history(args) -> int:
    rows = connect().execute("SELECT * FROM runs ORDER BY id DESC LIMIT ?", (args.limit,)).fetchall()
    if args.json:
        print(json.dumps([{"at": r["at"], "overall": r["overall"], "results": json.loads(r["results"])} for r in rows]))
        return 0
    for r in rows:
        stamp = time.strftime("%m-%d %H:%M", time.localtime(r["at"]))
        bad = [x["id"] + "=" + x["status"] for x in json.loads(r["results"]) if x["status"] != "pass"]
        print(f"{stamp} {r['overall']:4} {' '.join(bad) or 'all pass'}")
    return 0 if rows else 0


def cmd_tools(args) -> int:
    """Her autonomous tool use from the latest recorded probe (no contact with Lynx)."""
    with connect() as db:
        row = db.execute("SELECT at, probe FROM runs WHERE probe IS NOT NULL ORDER BY id DESC LIMIT 1").fetchone()
    b = (json.loads(row["probe"]).get("behaviour") or {}) if row else {}
    if args.json:
        print(json.dumps(b))
        return 0
    if not b.get("six_hours"):
        print("no tool use recorded yet (the next run records it)")
        return 0
    hour = b.get("hour") or {}
    print(f"Lynx's tool use, probe at {time.strftime('%H:%M', time.localtime(row['at']))}: "
          f"{b.get('thoughts_hour', 0)} thoughts last hour, {b.get('thoughts_six_hours', 0)} in 6 h")
    print(f"{'tool':28} {'6h':>5} {'fail':>5} {'1h':>4} {'10m peak':>9}")
    for name, (n, f) in sorted(b["six_hours"].items(), key=lambda kv: -kv[1][0]):
        h = hour.get(name, {})
        print(f"{name:28} {n:5} {f:5} {h.get('calls', 0):4} {h.get('burst10', 0):9}")
    c = b.get("conversation")
    if c:
        print(f"memory: {c['turns']} turns + {c['summary_chars']}-char summary, {c['compactions']} compactions")
    return 0


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="lynx-selftest", description=__doc__.split("\n\n")[0])
    sub = parser.add_subparsers(dest="cmd", required=True)
    r = sub.add_parser("run", help="probe Lynx, judge, record")
    r.add_argument("--json", action="store_true")
    r.add_argument("--alert", action="append", default=[], help="forge-say NAME when an assertion turns to fail")
    s = sub.add_parser("status", help="latest run and since when each assertion holds")
    s.add_argument("--json", action="store_true")
    h = sub.add_parser("history", help="recent runs")
    h.add_argument("--limit", type=int, default=20)
    h.add_argument("--json", action="store_true")
    t = sub.add_parser("tools", help="her autonomous tool use from the latest run")
    t.add_argument("--json", action="store_true")
    args = parser.parse_args(argv)
    try:
        return {"run": cmd_run, "status": cmd_status, "history": cmd_history, "tools": cmd_tools}[args.cmd](args)
    except (OSError, sqlite3.Error, ValueError) as exc:
        print(f"lynx-selftest: {type(exc).__name__}: {exc}")
        return 2


if __name__ == "__main__":
    sys.exit(main())
