#!/usr/bin/env python3
"""Token limits of Noobia's cloud agents: how much of each 5-hour and weekly window is left.

    noobia-quota                       one line per cloud agent
    noobia-quota --json                the same, structured
    noobia-quota --agent gwyn --line   one agent's line ("tokens left: 5-hour 87% (resets 23:10), weekly 68% ...")
    noobia-quota --hook claude|codex|agy --agent NAME
                                       prompt hook: prints what that CLI expects, adding the line to the
                                       agent's context on every prompt (UserPromptSubmit / PreInvocation)

Sources, each the agent's own official figure (never an estimate):
- Gwyn (Claude Code): Anthropic's usage endpoint with Gwyn's OAuth login, the numbers /usage shows.
- Aria (Codex): the `rate_limits` Codex records with every turn in her newest rollout
  (primary = 5-hour window, secondary = weekly). A window whose reset time has passed is full again.
- Banshee (Antigravity): `agy -p /usage`, which asks Google for her quota without a model turn;
  the model family she uses (Gemini) is reported first.
- Dushich, Lynx, Aigel: local Qwen on Nexus, no cloud limit.

Results are cached for CACHE_S in ~/.local/state/noobia/quota.json so the Forge badge, the wall,
and every prompt hook can ask often without asking the providers often. Read-only; prints no
credentials.
"""

from __future__ import annotations

import fcntl
import glob
import json
import re
import os
from pathlib import Path
import shutil
import subprocess
import sys
import time
import urllib.request

HOME = Path(os.environ.get("HOME", "/home/aria"))
STATE = Path(os.environ.get("NOOBIA_STATE", HOME / ".local/state/noobia"))
CACHE = STATE / "quota.json"
CACHE_S = 60
# Anthropic's usage endpoint answers 429 when asked every minute: ask it at most every 5 min,
# and after a 429 wait 15 min. Figures between checks are the last good ones.
MIN_AGE_S = {"gwyn": 300}
BACKOFF_S = 900
CLAUDE_CREDENTIALS = Path(os.environ.get("NOOBIA", "/noobia")) / "gwyn-app-nub/private/claude/.credentials.json"
CODEX_HOMES = {"aria": HOME / ".codex"}
LOCAL = {"dushich": "Dushich", "lynx": "Lynx", "aigel": "Aigel"}
CLOUD = {"aria": "Aria", "banshee": "Banshee", "gwyn": "Gwyn"}
ALIASES = {"gwyn app nub": "gwyn", "gwyn-app-nub": "gwyn", "solo dushich": "dushich"}


def window(name: str, remaining: float | None, resets_at: float | None) -> dict:
    return {"window": name, "remaining_pct": None if remaining is None else max(0, min(100, int(round(remaining)))),
            "resets_at": resets_at}


# -- sources -----------------------------------------------------------------------------------------
def claude() -> dict:
    cred = json.loads(CLAUDE_CREDENTIALS.read_text()).get("claudeAiOauth") or {}
    req = urllib.request.Request("https://api.anthropic.com/api/oauth/usage", headers={
        "Authorization": f"Bearer {cred['accessToken']}", "Accept": "application/json",
        "anthropic-beta": "oauth-2025-04-20", "User-Agent": "noobia-quota"})
    with urllib.request.urlopen(req, timeout=8) as resp:
        data = json.loads(resp.read())

    def parse(key, label):
        w = data.get(key) or {}
        u = w.get("utilization")
        at = w.get("resets_at")
        try:
            from datetime import datetime
            at = datetime.fromisoformat(at.replace("Z", "+00:00")).timestamp() if at else None
        except ValueError:
            at = None
        return window(label, None if u is None else 100 - u, at)
    return {"source": "Anthropic usage endpoint (Claude Code /usage)",
            "windows": [parse("five_hour", "5-hour"), parse("seven_day", "weekly")]}


def codex(codex_home: Path) -> dict:
    files = sorted(glob.glob(str(codex_home / "sessions/*/*/*/rollout-*.jsonl")), key=os.path.getmtime)[-8:]
    for path in reversed(files):
        with open(path, "rb") as f:
            f.seek(0, 2)
            f.seek(max(0, f.tell() - 3_000_000))
            lines = f.read().decode("utf-8", "replace").splitlines()
        for line in reversed(lines):
            if '"usage_limit_exceeded"' in line:      # her newest turn was refused: nothing left until the given time
                out = limited(line)
                if out:
                    return out
            if '"rate_limits"' not in line:
                continue
            try:
                d = json.loads(line)
            except ValueError:
                continue
            p = d.get("payload") or {}
            rl = p.get("rate_limits") or (p.get("info") or {}).get("rate_limits")
            if not isinstance(rl, dict) or not (rl.get("primary") or rl.get("secondary")):
                continue          # a record without windows (Codex writes one when the limit is hit)
            now = time.time()
            out = []
            for key in ("primary", "secondary"):
                w = rl.get(key) or {}
                minutes = w.get("window_minutes")
                label = "5-hour" if minutes == 300 else "weekly" if minutes == 10080 else f"{minutes} min"
                at = w.get("resets_at")
                used = w.get("used_percent")
                if at and at < now:   # the window reset since her last turn
                    used, at = 0.0, None
                out.append(window(label, None if used is None else 100 - used, at))
            return {"source": f"Codex rate_limits in {Path(path).name} ({d.get('timestamp', '')[:19]}Z)",
                    "plan": rl.get("plan_type"), "windows": out}
    raise LookupError("no rate_limits recorded by Codex yet")


def limited(line: str) -> dict | None:
    """A Codex turn that ended with usage_limit_exceeded: 0 % left until "try again at Dec 10th, 2026 6:51 PM" (local time)."""
    from datetime import datetime
    try:
        d = json.loads(line)
        err = (d.get("payload") or {}).get("error") or {}
    except ValueError:
        return None
    if err.get("codex_error_info") != "usage_limit_exceeded":
        return None
    m = re.search(r"try again at (\w+ \d+)(?:st|nd|rd|th)?, (\d{4}) (\d+:\d+ [AP]M)", err.get("message", ""))
    at = None
    if m:
        try:
            at = datetime.strptime(f"{m.group(1)} {m.group(2)} {m.group(3)}", "%b %d %Y %I:%M %p").timestamp()
        except ValueError:
            at = None
    bare = None if m else re.search(r"try again at (\d+:\d+ [AP]M)", err.get("message", ""))
    if bare:                      # a reset within a day has no date: the first such time after the refused turn
        from datetime import timedelta
        try:
            wrote = datetime.fromisoformat(d.get("timestamp", "").replace("Z", "+00:00")).astimezone()
            clock = datetime.strptime(bare.group(1), "%I:%M %p")
            when = wrote.replace(hour=clock.hour, minute=clock.minute, second=0, microsecond=0)
            at = (when if when > wrote else when + timedelta(days=1)).timestamp()
        except ValueError:
            at = None
    if at is not None and at < time.time():
        return None               # that limit is over; older records decide
    return {"source": f"Codex usage limit reached ({d.get('timestamp', '')[:19]}Z)", "plan": None,
            "windows": [window("limit", 0.0, at)]}


def antigravity() -> dict:
    agy = shutil.which("agy") or str(HOME / ".local/bin/agy")   # services' PATH lacks ~/.local/bin
    run = subprocess.run([agy, "-p", "/usage"], stdin=subprocess.DEVNULL, capture_output=True, text=True,
                         timeout=20, cwd=str(STATE))
    groups: dict[str, list] = {}
    from datetime import datetime
    for line in run.stdout.splitlines():
        f = line.split("\t")
        if len(f) != 4 or not f[2].endswith("%"):
            continue
        family, label, pct, at = f
        label = "5-hour" if "Five Hour" in label else "weekly" if "Weekly" in label else label
        try:
            ts = datetime.fromisoformat(at.replace("Z", "+00:00")).timestamp()
        except ValueError:
            ts = None
        groups.setdefault(family, []).append(window(label, float(pct[:-1]), ts if ts and ts > 86400 else None))
    if not groups:
        raise LookupError("agy /usage returned nothing: " + (run.stderr or run.stdout).strip()[-160:])
    order = sorted(groups, key=lambda fam: 0 if fam.lower().startswith("gemini") else 1)
    for ws in groups.values():
        ws.sort(key=lambda w: 0 if w["window"] == "5-hour" else 1)
    return {"source": "Antigravity /usage", "windows": groups[order[0]], "model_family": order[0],
            "other": {fam: groups[fam] for fam in order[1:]}}


SOURCES = {"gwyn": claude, "aria": lambda: codex(CODEX_HOMES["aria"]), "banshee": antigravity}


# -- cache ---------------------------------------------------------------------------------------------
def _load() -> dict:
    try:
        return json.loads(CACHE.read_text())
    except (OSError, ValueError):
        return {}


def get(agent: str, max_age: float = CACHE_S) -> dict:
    key = ALIASES.get(agent.strip().lower(), agent.strip().lower())
    if key in LOCAL:
        return {"agent": LOCAL[key], "local": True, "windows": [], "source": "local Qwen on Nexus: no cloud limit"}
    if key not in SOURCES:
        raise LookupError(f"unknown agent {agent!r}; cloud agents: {', '.join(CLOUD.values())}")
    max_age = max(max_age, MIN_AGE_S.get(key, 0))

    def fresh(c):
        return c and (time.time() - c.get("checked", 0) < max_age or time.time() < c.get("backoff_until", 0))

    cached = _load().get(key)
    if fresh(cached):
        return cached
    STATE.mkdir(parents=True, exist_ok=True)
    with open(STATE / ".quota.lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)          # one refresh at a time; others then read its result
        cached = _load().get(key)
        if fresh(cached):
            return cached
        try:
            result = {"agent": CLOUD[key], "local": False, **SOURCES[key](), "checked": time.time()}
        except Exception as exc:  # keep the last good figures (and when they were measured), marked stale
            prev = cached or {"agent": CLOUD[key], "local": False, "windows": []}
            # A window whose reset time has passed is full again, even if we could not ask.
            prev = {**prev, "windows": [window(w["window"], 100.0, None)
                                        if w.get("resets_at") and w["resets_at"] < time.time() else w
                                        for w in prev.get("windows", [])]}
            result = {**prev, "error": f"{type(exc).__name__}: {exc}"[:200], "checked": time.time(),
                      "measured": prev.get("measured", prev.get("checked"))}
            if "429" in str(exc):
                result["backoff_until"] = time.time() + BACKOFF_S
        else:
            result["measured"] = result["checked"]
        data = _load()
        data[key] = result
        tmp = CACHE.with_suffix(".tmp")
        tmp.write_text(json.dumps(data, indent=1))
        tmp.replace(CACHE)
        return result


def cached(agent: str) -> dict | None:
    """The last known figures, without asking any provider (for the Forge window's draw loop)."""
    key = ALIASES.get(agent.strip().lower(), agent.strip().lower())
    if key in LOCAL:
        return get(key)
    return _load().get(key)


def refresh_all() -> None:
    """Refresh every cloud agent whose figures are older than CACHE_S (the presence service calls this)."""
    for key in CLOUD:
        get(key)


def until(at: float) -> str:
    """'2h 17m', '3d 4h': how long until a reset."""
    s = max(0, int(at - time.time()))
    d, h, m = s // 86400, s % 86400 // 3600, s % 3600 // 60
    return f"{d}d {h}h" if d else f"{h}h {m}m" if h else f"{m}m"


def advice(q: dict) -> str:
    """What a low window means: wait for a reset that is near, or hand off."""
    # Tom 2026-12-04: the weekly budget is for using; warn only near its very end.
    limit = {"weekly": 3, "5-hour": 25}       # the documented hand-off lines (lynx/FINISHING.md)
    low = [w for w in q.get("windows", []) if w["remaining_pct"] is not None
           and w["remaining_pct"] <= limit.get(w.get("window"), 15)]
    if not low:
        return ""
    w = min(low, key=lambda x: x["remaining_pct"])
    if w.get("resets_at") and w["resets_at"] - time.time() <= 45 * 60:
        return f". {w['window']} is low but resets in {until(w['resets_at'])}: finish small steps or wait for the reset."
    return (f". {w['window']} is low ({w['remaining_pct']}%): finish or hand off cleanly (forge-db note, forge-say "
            "to a Noob with tokens left; see noobia-quota) before you run out.")


def line(q: dict) -> str:
    if q.get("local"):
        return f"{q['agent']}: local model, no cloud token limit."
    parts = []
    for w in q.get("windows", []):
        pct = "?" if w["remaining_pct"] is None else f"{w['remaining_pct']}%"
        at = w.get("resets_at")
        fmt = "%H:%M" if at and at - time.time() < 20 * 3600 else "%a %d %b %H:%M"
        when = f" (resets {time.strftime(fmt, time.localtime(at))}, in {until(at)})" if at else ""
        parts.append(f"{w['window']} {pct}{when}")
    text = f"{q['agent']} tokens left: " + (", ".join(parts) if parts else "unknown")
    if q.get("model_family"):
        text += f" [{q['model_family']}]"
    measured = q.get("measured") or q.get("checked")
    if q.get("error") and measured and time.time() - measured > 1800:   # only when the figures are old
        text += f" (figures from {time.strftime('%H:%M', time.localtime(measured))}; last check failed)"
    return text + advice(q)


def badge(q: dict) -> str:
    """Compact form for the Forge window: 'H/W: 87% / 68%'."""
    if q.get("local"):
        return "Local: 100%"
    pct = {w["window"]: w["remaining_pct"] for w in q.get("windows", [])}
    fmt = lambda v: "--%" if v is None else f"{v}%"
    return f"H/W: {fmt(pct.get('5-hour'))} / {fmt(pct.get('weekly'))}"


def hook(kind: str, agent: str) -> str:
    """Output for a prompt hook; never fails the prompt."""
    try:
        text = "[noobia-quota] " + line(get(agent))
    except Exception as exc:  # noqa: BLE001
        text = f"[noobia-quota] token limits unavailable ({type(exc).__name__})"
    if kind == "claude":      # Claude Code UserPromptSubmit: stdout is added as context
        return text
    if kind == "codex":       # Codex UserPromptSubmit: Claude-compatible JSON
        return json.dumps({"hookSpecificOutput": {"hookEventName": "UserPromptSubmit", "additionalContext": text}})
    if kind == "agy":         # Antigravity PreInvocation: once per turn, as a system message
        try:
            payload = json.loads(sys.stdin.read() or "{}")
        except ValueError:
            payload = {}
        mark = f"{payload.get('conversationId')}:{payload.get('initialNumSteps')}"
        seen = STATE / ".quota-agy-turn"
        try:
            if seen.read_text() == mark:
                return "{}"
        except OSError:
            pass
        seen.write_text(mark)
        return json.dumps({"injectSteps": [{"systemMessage": {"systemMessage": text}}]})
    raise ValueError("hook kind must be claude, codex, or agy")


def main(argv: list[str]) -> int:
    args = list(argv)
    def opt(name):
        if name in args:
            i = args.index(name)
            value = args[i + 1] if i + 1 < len(args) else ""
            del args[i:i + 2]
            return value
        return None
    agent, kind = opt("--agent"), opt("--hook")
    if kind:
        print(hook(kind, agent or ""))
        return 0
    agents = [agent] if agent else list(CLOUD) + list(LOCAL)
    try:
        results = [get(a) for a in agents]
    except LookupError as exc:
        print(json.dumps({"error": str(exc)}))
        return 2
    if "--json" in args:
        print(json.dumps(results if not agent else results[0], indent=1))
    elif "--badge" in args:
        print(badge(results[0]))
    else:
        print("\n".join(line(q) for q in results))
    return 0


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
