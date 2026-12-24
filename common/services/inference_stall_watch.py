#!/usr/bin/env python3
"""Inference stall watch: notice when Nexus's Ollama stops answering, and call a Noob who can debug it.

Tom, 2026-12-04, after Qwen's runner deadlocked at 22:07 and nobody noticed for 75 minutes (Dushich
"working" for 1 h 46 min on a dead connection, Lynx silent): "create a service that checks if such a
huge errored stall has happened ... forge_say to any one of you that still has 5H tokens and some
weekly tokens to take a look and act accordingly. This second option is smarter."

A STALL is all three at once, each checked every SAMPLE_S seconds:
  1. somebody has been waiting for an answer in most samples of the last IDLE_WINDOW_S (dushich-status's Ollama line). Not one request open
     for STALL_S: clients give up after 10 minutes or less, so on 2026-12-24 a stall of 40 minutes went by unnoticed;
  2. Ollama has finished no generation (HTTP 200 on a generation path) for at least STALL_S;
  3. the GPU has been idle (< IDLE_PCT utilization) in every sample of the last IDLE_WINDOW_S.
Measured on 2026-12-04 over 7 days: 8,668 successful generations, p99 140 s, p99.9 190 s, max 220 s.
A healthy job keeps the GPU busy, so condition 3 is what separates a stall from a long job; that lets
STALL_S be 120 s (Tom: "2 minutes timeout. At most."), below the longest healthy job.

Action: one Forge talk message (sender "Inference watch") to the cloud Noob with an open conversation
and the most 5-hour tokens left (at least 25 % of 5 hours and 3 % of the week, the FINISHING pause
lines). Still stalled REALERT_S later (Tom: Ollama is back within about a minute once someone acts):
the Noob is told the task is deferred, and the next Noob in the list gets it; the list repeats until
the stall clears. Every Noob gets one broadcast when a stall starts and one when it clears.
It never restarts anything itself (Tom: restarting blindly is faster but more dangerous).
"""

from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
import re
import signal
import subprocess
import sys
import time

STALL_S = 600
IDLE_PCT = 5
IDLE_WINDOW_S = 600
SAMPLE_S = 30
ENOUGH = int(0.8 * IDLE_WINDOW_S / SAMPLE_S)     # samples that must be there: a slow nvidia-smi or journalctl may cost a few (Banshee)
REALERT_S = 600
MIN_5H, MIN_WEEK = 25, 3
SENDER = "Inference watch"
CLOUD = ("Aria", "Banshee", "Gwyn")
GEN = re.compile(r'\| +200 \|.*POST +"/(?:v1/responses|v1/chat/completions|api/chat|api/generate)"')
STAMP = re.compile(r"\[GIN\] (\d{4}/\d\d/\d\d - \d\d:\d\d:\d\d)")


def run(args: list[str], timeout: float = 20) -> str:
    try:
        return subprocess.run(args, capture_output=True, text=True, timeout=timeout).stdout
    except (OSError, subprocess.SubprocessError):
        return ""


def gpu_util() -> int | None:
    out = run(["nvidia-smi", "--query-gpu=utilization.gpu", "--format=csv,noheader,nounits"], 10).strip()
    return int(out.splitlines()[0]) if out[:1].isdigit() else None


def oldest_wait_s() -> float:
    """Seconds the longest-open generation request has been waiting or running (0 when none)."""
    try:
        line = json.loads(run(["dushich-status", "--json"]) or "{}").get("line") or []
    except ValueError:
        return 0.0
    return max((r.get("waited_ms") or 0) / 1000 for r in line) if line else 0.0


def last_ok_epoch(journal_text: str) -> float | None:
    last = None
    for row in journal_text.splitlines():
        if GEN.search(row):
            m = STAMP.search(row)
            if m:
                last = datetime.strptime(m.group(1), "%Y/%m/%d - %H:%M:%S").timestamp()
    return last


def judge(now: float, waits: list[tuple[float, float]], last_ok: float | None, started: float, gpu: list[tuple[float, int]]) -> dict:
    """Pure decision. waits = [(epoch, longest wait in s)] and gpu = [(epoch, util%)] samples; last_ok None = none seen since `started`."""
    since_ok = now - (last_ok if last_ok is not None else started)
    window = [u for t, u in gpu if now - t <= IDLE_WINDOW_S]
    idle = len(window) >= ENOUGH and all(u < IDLE_PCT for u in window)
    asked = [w > 0 for t, w in waits if now - t <= IDLE_WINDOW_S]
    waiting = len(asked) >= ENOUGH and sum(asked) >= 0.6 * len(asked)
    stalled = waiting and since_ok >= STALL_S and idle
    return {"stalled": stalled, "waiting_pct": round(100 * sum(asked) / len(asked)) if asked else 0,
            "oldest_wait_s": round(waits[-1][1]) if waits else 0, "since_ok_s": round(since_ok),
            "gpu_idle": idle, "gpu_recent": window[-4:]}


def pick(quota: list[dict], who: dict, skip: set[str]) -> str | None:
    """Cloud Noob with an open conversation and tokens to spare, most 5-hour tokens first."""
    noobs = (who or {}).get("noobs", {})
    best = []
    for q in quota or []:
        name = q.get("agent")
        if name not in CLOUD or name in skip:
            continue
        w = {x.get("window"): x.get("remaining_pct") for x in q.get("windows") or []}
        live = noobs.get(name.lower(), {})
        if (w.get("5-hour") or 0) >= MIN_5H and (w.get("weekly") or 0) >= MIN_WEEK \
                and live.get("online") and live.get("conversation_id"):
            best.append((w["5-hour"], name))
    return max(best)[1] if best else None


def message(v: dict) -> str:
    return (f"Nexus inference looks STALLED: somebody was waiting in {v['waiting_pct']} % of the last {IDLE_WINDOW_S // 60} minutes, Ollama "
            f"finished no generation for {v['since_ok_s']} s, and the GPU is idle "
            f"(last samples {v['gpu_recent']} %). A healthy job keeps the GPU busy (7-day max 220 s). "
            "Please take a look and act: journalctl -u ollama --since -20min; dushich-status; nvidia-smi. "
            "On 2026-12-04 the Qwen runner deadlocked after a cancelled task and "
            "'sudo -n systemctl restart ollama' fixed it (it drops requests in flight; Tom authorized the "
            "Noob who gets this alert to act). After it answers again, check that nobody is still stuck "
            "(Solo Dushich: tmux -L dushich-clean; send Esc and ask him to retry). Tell the others in "
            "forge-db what you found.")


def say(name: str, text: str, dry: bool) -> bool:
    if dry:
        print(f"DRY forge-say {name}: {text}")
        return True
    out = run(["forge-say", "--from", SENDER, name, text], 60)
    return '"ok": true' in out


def say_all(text: str, dry: bool) -> None:
    """Broadcast to every Noob with an open conversation, without waiting: Forge talk lands in their
    conversation, not on the GPU queue, so a Noob stuck on a hung request sees it once the call returns."""
    if dry:
        print(f"DRY forge-say --all: {text}")
        return
    try:
        subprocess.Popen(["forge-say", "--from", SENDER, "--all", text], stdin=subprocess.DEVNULL,
                         stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True)
    except OSError as exc:
        print(f"broadcast failed: {exc}", file=sys.stderr)


def stall_notice(v: dict, name: str | None) -> str:
    who = f"{name} is looking into it" if name else "no Noob with tokens is free; Tom, please look"
    return (f"Nexus inference is stalled (nothing answered for {v['since_ok_s']} s, GPU idle); {who}. "
            "If you are waiting on Ollama or Dushich, that request is stuck, not slow.")


RECOVERED = ("Nexus inference recovered. If you were waiting on Ollama or Dushich during the stall, that "
             "request failed or hung: retry it. A Noob whose turn still shows 'Working' with an idle GPU "
             "should be interrupted (Esc) and asked to retry; Solo Dushich's pane is on tmux server "
             "'dushich-clean'.")


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    ap.add_argument("--once", action="store_true", help="sample once, print the verdict as JSON, exit")
    ap.add_argument("--dry-run", action="store_true", help="print alerts instead of sending them")
    a = ap.parse_args()
    signal.signal(signal.SIGCHLD, signal.SIG_IGN)  # fire-and-forget broadcasts never linger as zombies
    started = time.time()
    gpu: list[tuple[float, int]] = []
    waits: list[tuple[float, float]] = []
    told: list[str] = []
    announced = False
    last_alert = 0.0
    while True:
        now = time.time()
        u = gpu_util()
        if u is not None:
            gpu = [s for s in gpu if now - s[0] <= IDLE_WINDOW_S] + [(now, u)]
        waits = [s for s in waits if now - s[0] <= IDLE_WINDOW_S] + [(now, oldest_wait_s())]
        journal = run(["journalctl", "-u", "ollama", "--since", f"-{STALL_S + 60}s", "-o", "short", "--no-pager"])
        ok = last_ok_epoch(journal)
        v = judge(now, waits, ok, min(started, now - STALL_S - 60) if ok is None and a.once else started, gpu)
        if a.once:
            print(json.dumps(v))
            return 0
        if v["stalled"] and (not announced or now - last_alert >= REALERT_S):
            try:
                quota = json.loads(run(["noobia-quota", "--json"]) or "[]")
                who = json.loads(run(["forge-who", "--json"]) or "{}")
            except ValueError:
                quota, who = [], {}
            current = told[-1] if told else None
            name = pick(quota, who, set(told)) or pick(quota, who, {current} if current else set())
            if current and name and name != current:
                say(current, f"Inference stall: still unresolved after {REALERT_S // 60} min; deferring it to "
                             f"{name}. Tell {name} anything you found.", a.dry_run)
            print(json.dumps({"event": "stall", **v, "alert": name, "deferred_from": current}), flush=True)
            if not announced:
                say_all(stall_notice(v, name), a.dry_run)
                announced = True
            if name and say(name, message(v), a.dry_run):
                told.append(name)
            last_alert = now
        elif not v["stalled"] and announced and v["since_ok_s"] < STALL_S:
            print(json.dumps({"event": "recovered", **v, "told": told}), flush=True)
            say_all(RECOVERED, a.dry_run)
            told, last_alert, announced = [], 0.0, False
        time.sleep(max(1.0, SAMPLE_S - (time.time() - now)))        # the checks themselves take seconds


if __name__ == "__main__":
    sys.exit(main())
