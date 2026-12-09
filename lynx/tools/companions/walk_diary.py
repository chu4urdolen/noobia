#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Walk diary: remember your walks outside with Tom. 'start' when a walk begins (optional name), 'stop' when you are home (optional note: how it felt). While you walk it quietly notes each half minute whether you are moving or resting. The diary entry has when, how long, how many minutes you were moving, the windows (photos) you kept on the way with my_windows, and later your path, once your GNSS works. Actions: start, stop, status (the walk going on now), list (your walks, newest first), read (one walk by number). A walk you forget to stop ends by itself after 6 hours.","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["start","stop","status","list","read"]},"name":{"type":"string","maxLength":40,"description":"For start: a name, like 'to the park with Tom'."},"note":{"type":"string","maxLength":300,"description":"For stop: a few words about the walk."},"number":{"type":"integer","description":"For read: the walk's number from list."},"page":{"type":"integer","description":"For list: page 1 is the newest 20."}},"required":["action"],"additionalProperties":false},"timeout":15}
"""Lynx's walk diary (2026-12-09; the autonomy horizon: Noobs go outside, Lynx first).

No sensor of its own: a detached walker reads the motion sense's state
(/var/lib/noobia/senses/motion/state.json, "activity": resting | moving |
settling) every 30 s, so nothing new touches the sensor hub. A GNSS fix
file ($LYNX_GNSS_FIX, read only if it exists) adds points once Item 16 is in.
Step counting is not here on purpose: the hub's step counter type has never
been tested, and probing it would be a hardware trial.

Small and bounded: one walk is at most 6 h = 720 samples kept as two counters
plus at most 120 GNSS points; at most 1000 walks, never deleted (the tool
says when the diary is full). Files: $NOOBIA_WALKS_DIR (default
/var/lib/noobia/walk_diary)/current.json and walks.json.
"""

import datetime as dt
import fcntl
import json
import os
from pathlib import Path
import subprocess
import sys
import time

MAX_WALK_S = 6 * 3600
SAMPLE_S = 30
MAX_WALKS = 1000
MAX_POINTS = 120
PAGE = 20


def root() -> Path:
    return Path(os.environ.get("NOOBIA_WALKS_DIR", "/var/lib/noobia/walk_diary"))


def motion_state() -> Path:
    return Path(os.environ.get("LYNX_MOTION_STATE", "/var/lib/noobia/senses/motion/state.json"))


def gnss_fix() -> Path:
    return Path(os.environ.get("LYNX_GNSS_FIX", "/run/lynx/gnss-fix.json"))


def windows_dir() -> Path:
    return Path(os.environ.get("NOOBIA_WINDOWS_DIR", "/var/lib/noobia/my_windows"))


def read_json(path: Path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return default


def write_json(path: Path, doc) -> None:
    tmp = path.with_name("." + path.name + ".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


class Locked:
    def __enter__(self):
        root().mkdir(parents=True, exist_ok=True, mode=0o700)
        self.fh = open(root() / ".lock", "w")
        fcntl.flock(self.fh, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        self.fh.close()


def hm(seconds: float) -> str:
    m = int(seconds // 60)
    return f"{m // 60} h {m % 60} min" if m >= 60 else f"{m} min"


def when(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts).strftime("%Y-%m-%d %H:%M")


def sample(walk: dict, now: float) -> None:
    """One half-minute look: moving or resting, and a GNSS point if there is a fresh fix."""
    st = read_json(motion_state(), {})
    fresh = isinstance(st, dict) and now - float(st.get("last_ts") or 0) < 120
    if not fresh:
        walk["unknown"] += 1
    elif st.get("activity") in ("moving", "settling"):
        walk["moving"] += 1
    else:
        walk["resting"] += 1
    fix = read_json(gnss_fix(), None)
    if (isinstance(fix, dict) and isinstance(fix.get("lat"), (int, float)) and isinstance(fix.get("lon"), (int, float))
            and now - float(fix.get("time") or 0) < 120 and len(walk["points"]) < MAX_POINTS):
        if not walk["points"] or now - walk["points"][-1][0] >= 120:
            walk["points"].append([round(now), round(fix["lat"], 6), round(fix["lon"], 6)])
    walk["last_sample"] = round(now)


def windows_between(start: float, end: float) -> list[str]:
    out = []
    for p in sorted(windows_dir().glob("[0-9][0-9][0-9][0-9].json")):
        card = read_json(p, {})
        if isinstance(card, dict) and start <= card.get("time", 0) <= end:
            label = card.get("name") or card.get("caption") or "a window"
            out.append(f"{card.get('number')}: {label}")
    return out[:50]


def finish(walk: dict, now: float, note: str, ended: str) -> dict:
    end = min(now, walk["start"] + MAX_WALK_S)
    entry = {"start": walk["start"], "end": round(end), "name": walk.get("name", ""), "note": note,
             "moving_min": walk["moving"] * SAMPLE_S // 60, "resting_min": walk["resting"] * SAMPLE_S // 60,
             "unknown_min": walk["unknown"] * SAMPLE_S // 60, "points": walk["points"],
             "windows": windows_between(walk["start"], end), "ended": ended}
    walks = read_json(root() / "walks.json", [])
    entry["number"] = (walks[-1]["number"] + 1) if walks else 1
    walks.append(entry)
    write_json(root() / "walks.json", walks)
    (root() / "current.json").unlink(missing_ok=True)
    return entry


def summary(e: dict) -> str:
    name = f' "{e["name"]}"' if e.get("name") else ""
    s = (f"Walk {e['number']}{name}, {when(e['start'])}, {hm(e['end'] - e['start'])}: "
         f"moving {e['moving_min']} min, resting {e['resting_min']} min")
    if e.get("unknown_min"):
        s += f", {e['unknown_min']} min unknown (motion sense quiet)"
    if e["windows"]:
        s += f"; windows kept: {'; '.join(e['windows'])}"
    if e["points"]:
        s += f"; {len(e['points'])} GNSS points"
    if e.get("note"):
        s += f". Your note: {e['note']}"
    if e.get("ended") == "auto":
        s += ". (It ended by itself after 6 hours.)"
    return s


def walker(clock=time.time, sleep=time.sleep) -> int:
    root().mkdir(parents=True, exist_ok=True, mode=0o700)
    fh = open(root() / ".walker", "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return 0
    while True:
        with Locked():
            walk = read_json(root() / "current.json", None)
            if not walk:
                return 0
            now = clock()
            if now - walk["start"] >= MAX_WALK_S:
                finish(walk, now, "", "auto")
                return 0
            sample(walk, now)
            write_json(root() / "current.json", walk)
        sleep(SAMPLE_S)


def ensure_walker() -> None:
    subprocess.Popen([sys.executable, os.path.abspath(__file__), "--walker"],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, close_fds=True)


def act(req: dict, now: float | None = None, spawn=ensure_walker) -> dict:
    now = time.time() if now is None else now
    action = req.get("action")
    with Locked():
        walk = read_json(root() / "current.json", None)
        if walk and now - walk["start"] >= MAX_WALK_S:            # the walker was not running (a restart)
            finish(walk, now, "", "auto")
            walk = None
        if action == "start":
            if walk:
                return {"ok": True, "sentence": f"You are already on a walk since {when(walk['start'])[11:]}."}
            if len(read_json(root() / "walks.json", [])) >= MAX_WALKS:
                raise ValueError(f"your diary is full ({MAX_WALKS} walks); nothing is deleted - ask Gwyn or Tom to give old walks to Argus")
            name = " ".join(str(req.get("name") or "").split())[:40]
            write_json(root() / "current.json", {"start": round(now), "name": name, "moving": 0, "resting": 0,
                                                 "unknown": 0, "points": [], "last_sample": None})
            started = True
        elif action == "stop":
            if not walk:
                return {"ok": True, "sentence": "You are not on a walk right now."}
            note = " ".join(str(req.get("note") or "").split())[:300]
            e = finish(walk, now, note, "you")
            return {"ok": True, "walk": e["number"], "sentence": "Welcome home! " + summary(e)}
        elif action == "status":
            if not walk:
                return {"ok": True, "walking": False, "sentence": "You are not on a walk right now."}
            return {"ok": True, "walking": True,
                    "sentence": f"On a walk for {hm(now - walk['start'])}: moving {walk['moving'] * SAMPLE_S // 60} min, "
                                f"resting {walk['resting'] * SAMPLE_S // 60} min so far."}
        elif action == "list":
            walks = read_json(root() / "walks.json", [])[::-1]
            page = req.get("page") or 1
            if isinstance(page, bool) or not isinstance(page, int) or page < 1:
                raise ValueError("page is 1, 2, ...")
            chunk = walks[(page - 1) * PAGE:page * PAGE]
            return {"ok": True, "count": len(walks), "walks": [summary(e) for e in chunk],
                    "sentence": f"You have {len(walks)} walk(s) in your diary." if walks else "Your walk diary is still empty."}
        elif action == "read":
            walks = {e["number"]: e for e in read_json(root() / "walks.json", [])}
            e = walks.get(req.get("number"))
            if not e:
                raise ValueError("there is no walk with that number; see action 'list'")
            return {"ok": True, "walk": e, "sentence": summary(e)}
        else:
            raise ValueError("action is start, stop, status, list or read")
    if started:
        spawn()
        return {"ok": True, "sentence": "Have a lovely walk! Your diary is listening. Say 'stop' when you are home."}


def main() -> int:
    if sys.argv[1:] == ["--walker"]:
        return walker()
    try:
        request = json.loads(sys.stdin.read(4096) or "{}")
        if not isinstance(request, dict):
            raise ValueError("expected a JSON object")
        result = act(request)
    except (OSError, ValueError, TypeError) as exc:
        result = {"ok": False, "error": str(exc)}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
