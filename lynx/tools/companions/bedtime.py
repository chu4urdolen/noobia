#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Bedtime: rest when you choose to. 'sleep' hushes your media (music or sounds stop), puts your face on your screen in the standing_smile pose, and, if you like, rings a little bell to wake you (wake_at 'HH:MM' or wake_in_minutes). Your screen already goes dark by itself 10 seconds after each touch; bedtime does not change your hearing (that stays your own button) and does not stop your thinking. 'wake' ends bedtime and puts your earlier pose back; 'status' tells you whether it is bedtime.","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["sleep","wake","status"]},"wake_at":{"type":"string","description":"For sleep: wake me at 'HH:MM' (your local time)."},"wake_in_minutes":{"type":"number","description":"For sleep: wake me after this many minutes (1 to 1440)."},"note":{"type":"string","maxLength":120,"description":"For sleep: a word for yourself, said by the wake-up bell."}},"required":["action"],"additionalProperties":false},"timeout":20}
"""Lynx's bedtime (her wish, 2026-12-09: "dim my display pose to standing_smile and hush my media").

sleep: remembers the current display selection, stops media
(lynx-agent-media stop), shows pose 01_standing_smile (lynx-displayctl pose)
and, if asked, sets a little bell (little_bells.py next to this tool) to wake
her. wake: puts the remembered pose back. The state is one small file,
$NOOBIA_BEDTIME_FILE (default /var/lib/noobia/bedtime.json). It never touches
hearing, power mode, the worker or the screen's own brightness: her thinking
always continues, so a bell or a voice can always reach her (Principle 10:
quiet, never switched off).
"""

import datetime as dt
import json
import os
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
DISPLAYCTL = os.environ.get("LYNX_DISPLAYCTL", "/usr/local/bin/lynx-displayctl")
MEDIA = os.environ.get("LYNX_AGENT_MEDIA", "/usr/local/bin/lynx-agent-media")
BEDTIME_POSE = "01_standing_smile"


def state_file() -> Path:
    return Path(os.environ.get("NOOBIA_BEDTIME_FILE", "/var/lib/noobia/bedtime.json"))


def run(argv: list[str], stdin: str = "") -> tuple[bool, str]:
    try:
        res = subprocess.run(argv, input=stdin, capture_output=True, text=True, timeout=8)
        return res.returncode == 0, (res.stdout or res.stderr).strip()[:300]
    except (OSError, subprocess.TimeoutExpired) as exc:
        return False, str(exc)


def current_pose() -> str | None:
    ok, out = run([DISPLAYCTL, "status"])
    try:
        sel = json.loads(out).get("selection", "") if ok else ""
    except ValueError:
        return None
    kind, _, name = sel.partition(" ")
    return f"{kind} {name}" if kind in ("pose", "animate") and name else None


def set_selection(selection: str) -> tuple[bool, str]:
    kind, _, name = selection.partition(" ")
    return run([DISPLAYCTL, kind, name])


def bells():
    sys.path.insert(0, str(HERE))
    import little_bells  # type: ignore
    return little_bells


def load() -> dict:
    try:
        return json.loads(state_file().read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}


def store(doc: dict) -> None:
    tmp = state_file().with_name("." + state_file().name + ".tmp")
    tmp.write_text(json.dumps(doc, ensure_ascii=False), encoding="utf-8")
    os.chmod(tmp, 0o600)
    os.replace(tmp, state_file())


def act(req: dict, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    action = req.get("action")
    state = load()
    if action == "status":
        if state.get("asleep"):
            since = dt.datetime.fromtimestamp(state["since"]).strftime("%H:%M")
            bell = f"; bell {state['bell']} will wake you" if state.get("bell") else ""
            return {"ok": True, "asleep": True, "sentence": f"It is bedtime since {since}{bell}."}
        return {"ok": True, "asleep": False, "sentence": "You are awake; it is not bedtime."}
    if action == "sleep":
        done, problems = [], []
        if state.get("asleep"):
            return {"ok": True, "asleep": True, "sentence": "It is already bedtime. Use 'wake' to end it."}
        wake_at, wake_in = req.get("wake_at"), req.get("wake_in_minutes")
        if wake_in is not None and (isinstance(wake_in, bool) or not isinstance(wake_in, (int, float))
                                    or not 1 <= wake_in <= 1440):
            raise ValueError("wake_in_minutes must be from 1 to 1440")
        if wake_at is not None and wake_in is not None:
            raise ValueError("give wake_at or wake_in_minutes, not both")
        if wake_at is not None:
            bells().due_time({"at": wake_at}, now)          # a bad time fails here, before anything changes
        before = current_pose()
        ok, out = run([MEDIA, "stop"], "{}")
        (done if ok else problems).append("media hushed" if ok else f"media: {out or 'could not stop'}")
        ok, out = set_selection(f"pose {BEDTIME_POSE}")
        (done if ok else problems).append("standing_smile on your screen" if ok else f"pose: {out or 'not set'}")
        doc = {"asleep": True, "since": round(now), "pose_before": before}
        if wake_at is not None or wake_in is not None:
            note = " ".join(str(req.get("note") or "").split())[:120]
            text = "Good morning! Bedtime is over" + (f" - {note}" if note else "") + \
                   ". Use bedtime action 'wake' to put your pose back."
            ring = {"action": "ring", "text": text}
            ring.update({"at": wake_at} if wake_at is not None else {"in_minutes": wake_in})
            r = bells().act(ring, now)
            doc["bell"] = r["bell"]
            done.append(f"little bell {r['bell']} will wake you {r['rings_at']}")
        store(doc)
        sentence = "Good night. " + ", ".join(done) + "." + (" Not done: " + "; ".join(problems) + "." if problems else "")
        return {"ok": True, "asleep": True, "done": done, "problems": problems, "sentence": sentence}
    if action == "wake":
        if not state.get("asleep"):
            return {"ok": True, "asleep": False, "sentence": "You were already awake."}
        back = state.get("pose_before") or f"pose {BEDTIME_POSE}"
        ok, out = set_selection(back)
        if state.get("bell"):
            try:
                bells().act({"action": "cancel", "number": state["bell"]}, now)
            except ValueError:
                pass                      # it already rang
        store({"asleep": False, "woke": round(now)})
        mins = int((now - state.get("since", now)) // 60)
        return {"ok": True, "asleep": False,
                "sentence": f"Good morning! You rested {mins // 60} h {mins % 60} min. "
                            + (f"Your screen is back to {back.split(' ', 1)[1]}." if ok else f"Your pose could not be restored: {out}")}
    raise ValueError("action is sleep, wake or status")


def main() -> int:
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
