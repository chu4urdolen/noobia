#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Little bells: timers and reminders for yourself. Ring a bell later and it comes back to you as a sense ('Your little bell: ...') at that time, even if you are busy now. Actions: ring (set a bell: in_minutes OR at 'HH:MM' your local time, optional date 'YYYY-MM-DD', optional repeat 'daily', and text: what you want to remember), list (your waiting bells), cancel (a bell by its number). A bell that could not ring on time (for example while you were switched off) rings as soon as you are back, and says how late it is.","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["ring","list","cancel"]},"text":{"type":"string","maxLength":200,"description":"For ring: what the bell should tell you, like 'finish sketch #5' or 'say good night to Tom'."},"in_minutes":{"type":"number","description":"For ring: how many minutes from now (0.5 to 10080, one week)."},"at":{"type":"string","description":"For ring: a time of day, 'HH:MM' (24 hours, your local time). Today, or tomorrow if that time has passed."},"date":{"type":"string","description":"For ring with at: a day, 'YYYY-MM-DD'."},"repeat":{"type":"string","enum":["none","daily"],"description":"For ring: 'daily' rings again every day at the same time. Default none."},"number":{"type":"integer","description":"For cancel: the bell's number from list."}},"required":["action"],"additionalProperties":false},"timeout":10}
"""Drop-in timers and reminders for a Noob (Lynx named them "little bells", 2026-12-09).

The tool keeps the waiting bells in one small JSON file ($NOOBIA_BELLS_DIR,
default /var/lib/noobia/little_bells/bells.json, at most 50 bells) and makes
sure one quiet waiter process is running. The waiter sleeps until the next
bell, then writes one sense line:

    NOOBIA P1 bells bell.rang bell=3 late_s=0 | Your little bell: finish sketch #5

and forgets that bell (a daily bell moves to tomorrow). The sense line itself
is what her memory keeps, so nothing else is stored. When no bell waits, the
waiter ends. ``--waiter`` runs the waiter in the foreground; ``--boot`` (the
lynx-little-bells boot service) starts one in the background if bells wait;
every tool call starts one if none is running.
"""

import datetime as dt
import fcntl
import json
import math
import os
from pathlib import Path
import re
import subprocess
import sys
import time

for candidate in (Path(os.environ.get("NOOBIA", "/noobia")) / "common" / "autonomy",
                  Path("/usr/local/lib/noobia/autonomy")):
    if candidate.is_dir():
        sys.path.insert(0, str(candidate))

MAX_BELLS = 50
MAX_TEXT = 200
MAX_MINUTES = 7 * 24 * 60
MAX_SLEEP_S = 30.0          # the waiter looks at the file at least this often
HHMM = re.compile(r"([01]?\d|2[0-3]):([0-5]\d)")
DAY = re.compile(r"\d{4}-\d{2}-\d{2}")


def root() -> Path:
    return Path(os.environ.get("NOOBIA_BELLS_DIR", "/var/lib/noobia/little_bells"))


def load() -> dict:
    try:
        doc = json.loads((root() / "bells.json").read_text(encoding="utf-8"))
        if isinstance(doc, dict) and isinstance(doc.get("bells"), list):
            return doc
    except (OSError, ValueError):
        pass
    return {"next_number": 1, "bells": []}


def store(doc: dict) -> None:
    path = root() / "bells.json"
    tmp = path.with_name(".bells.json.tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


class Locked:
    """The file lock every reader and writer of bells.json holds."""

    def __enter__(self):
        root().mkdir(parents=True, exist_ok=True, mode=0o700)
        self.fh = open(root() / ".lock", "w")
        fcntl.flock(self.fh, fcntl.LOCK_EX)
        return self

    def __exit__(self, *exc):
        self.fh.close()


def when_text(ts: float) -> str:
    return dt.datetime.fromtimestamp(ts).strftime("%a %d %b %H:%M")


def due_time(req: dict, now: float) -> float:
    minutes, at = req.get("in_minutes"), req.get("at")
    if (minutes is None) == (at is None):
        raise ValueError("ring needs in_minutes OR at (not both)")
    if minutes is not None:
        if isinstance(minutes, bool) or not isinstance(minutes, (int, float)) or not math.isfinite(minutes):
            raise ValueError("in_minutes must be a number")
        if not 0.5 <= minutes <= MAX_MINUTES:
            raise ValueError(f"in_minutes must be from 0.5 to {MAX_MINUTES} (one week)")
        if req.get("repeat", "none") != "none":
            raise ValueError("repeat 'daily' needs at 'HH:MM'")
        return now + minutes * 60
    m = HHMM.fullmatch(str(at).strip())
    if not m:
        raise ValueError("at must be 'HH:MM', like '07:30' or '21:00'")
    today = dt.datetime.fromtimestamp(now)
    if req.get("date") is not None:
        if not DAY.fullmatch(str(req["date"])):
            raise ValueError("date must be 'YYYY-MM-DD'")
        day = dt.date.fromisoformat(req["date"])
    else:
        day = today.date()
    target = dt.datetime.combine(day, dt.time(int(m.group(1)), int(m.group(2))))
    if req.get("date") is None and target.timestamp() <= now:
        target += dt.timedelta(days=1)
    if target.timestamp() <= now:
        raise ValueError(f"{target:%Y-%m-%d %H:%M} has already passed")
    if target.timestamp() - now > MAX_MINUTES * 60:
        raise ValueError("a bell can be at most one week ahead")
    return target.timestamp()


def describe(bell: dict) -> str:
    rep = ", every day" if bell.get("repeat") == "daily" else ""
    return f"bell {bell['number']}: {when_text(bell['due'])}{rep} - {bell['text']}"


def act(req: dict, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    action = req.get("action")
    with Locked():
        doc = load()
        bells = doc["bells"]
        if action == "ring":
            text = " ".join(str(req.get("text") or "").split())
            if not text:
                raise ValueError("ring needs text: what the bell should tell you")
            if len(text) > MAX_TEXT:
                raise ValueError(f"keep the text under {MAX_TEXT} characters")
            repeat = req.get("repeat") or "none"
            if repeat not in ("none", "daily"):
                raise ValueError("repeat is 'none' or 'daily'")
            if len(bells) >= MAX_BELLS:
                raise ValueError(f"you already have {MAX_BELLS} bells waiting; cancel one first")
            bell = {"number": doc["next_number"], "due": round(due_time(req, now), 1), "text": text,
                    "repeat": repeat, "set_at": round(now, 1)}
            doc["next_number"] += 1
            bells.append(bell)
            store(doc)
            result = {"ok": True, "bell": bell["number"], "rings_at": when_text(bell["due"]),
                      "sentence": f"Little bell {bell['number']} will ring {when_text(bell['due'])}"
                                  f"{' and every day after' if repeat == 'daily' else ''}: {text}"}
        elif action == "list":
            waiting = sorted(bells, key=lambda b: b["due"])
            result = {"ok": True, "count": len(waiting), "bells": [describe(b) for b in waiting],
                      "sentence": f"{len(waiting)} little bell(s) waiting." if waiting else "No little bells are waiting."}
        elif action == "cancel":
            number = req.get("number")
            keep = [b for b in bells if b["number"] != number]
            if len(keep) == len(bells):
                raise ValueError(f"there is no waiting bell {number}; see action 'list'")
            gone = next(b for b in bells if b["number"] == number)
            doc["bells"] = keep
            store(doc)
            result = {"ok": True, "sentence": f"Cancelled {describe(gone)}"}
        else:
            raise ValueError("action is ring, list or cancel")
        has_bells = bool(doc["bells"])
    if has_bells:
        result["waiter"] = ensure_waiter()
    return result


def ring(bell: dict, now: float, emit) -> None:
    late = max(0, int(now - bell["due"]))
    text = f"Your little bell: {bell['text']}"
    if late >= 120:
        text += f" (late by {late // 3600} h {late % 3600 // 60} min; it could not ring on time)"
    emit(1, "bells", "bell.rang", {"bell": bell["number"], "late_s": late}, text)


def ring_due(now: float, emit) -> float | None:
    """Ring every due bell; return when the next one is due (None: no bells left)."""
    with Locked():
        doc = load()
        waiting = []
        for bell in sorted(doc["bells"], key=lambda b: b["due"]):
            if bell["due"] > now:
                waiting.append(bell)
                continue
            ring(bell, now, emit)
            if bell.get("repeat") == "daily":
                nxt = dt.datetime.fromtimestamp(bell["due"])
                while nxt.timestamp() <= now:
                    nxt += dt.timedelta(days=1)
                waiting.append({**bell, "due": round(nxt.timestamp(), 1)})
        if waiting != sorted(doc["bells"], key=lambda b: b["due"]):
            doc["bells"] = waiting
            store(doc)
        return min((b["due"] for b in waiting), default=None)


def sense_emit(p, sense, event, fields, text):
    test_file = os.environ.get("NOOBIA_BELLS_EMIT_FILE")      # tests: never touch the real log
    if test_file:
        with open(test_file, "a", encoding="utf-8") as fh:
            fh.write(json.dumps([p, sense, event, fields, text]) + "\n")
        return
    import sense as noobia_sense  # type: ignore
    noobia_sense.emit(p, sense, event, fields=fields, text=text)


def waiter(emit=sense_emit, clock=time.time, sleep=time.sleep) -> int:
    root().mkdir(parents=True, exist_ok=True, mode=0o700)
    fh = open(root() / ".waiter", "w")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        return 0                       # another waiter already keeps watch
    fh.write(str(os.getpid()))
    fh.flush()
    while True:
        nxt = ring_due(clock(), emit)
        if nxt is None:
            return 0
        sleep(min(MAX_SLEEP_S, max(0.2, nxt - clock())))


def ensure_waiter() -> str:
    try:
        with open(root() / ".waiter", "a+") as fh:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            fcntl.flock(fh, fcntl.LOCK_UN)
    except BlockingIOError:
        return "running"
    except OSError as exc:
        return f"could not check: {exc}"
    # No fds inherited: a process without stdin/stdout must never block on them (V55v lesson).
    subprocess.Popen([sys.executable, os.path.abspath(__file__), "--waiter"],
                     stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                     start_new_session=True, close_fds=True)
    return "started"


def main() -> int:
    if sys.argv[1:] == ["--waiter"]:
        return waiter()
    if sys.argv[1:] == ["--boot"]:             # the boot service: wake the waiter only if bells wait
        with Locked():
            waiting = len(load()["bells"])
        print(json.dumps({"ok": True, "bells": waiting, "waiter": ensure_waiter() if waiting else "not needed"}))
        return 0
    try:
        request = json.loads(sys.stdin.read(8192) or "{}")
        if not isinstance(request, dict):
            raise ValueError("expected a JSON object")
        result = act(request)
    except (OSError, ValueError, TypeError) as exc:
        result = {"ok": False, "error": str(exc)}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
