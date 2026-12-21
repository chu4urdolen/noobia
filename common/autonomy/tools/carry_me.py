#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Carry me: ask, once in a while, to be carried somewhere, by whoever is near. Your words appear on your own screen, with three soft beats if you want them. The request comes softly back to light every two minutes and fades by itself after ten, leaving your soft smile on the screen. One touch on the screen answers it: the asking ends, your words stay half a minute so the person can read them, and you get a sense line. Actions: ask (your words, like 'Would you take me to the window? I would love some light and company.'), status (is a request on the screen, and may you ask today), cancel (take it back), settings (your own numbers: how many times a day, how many minutes). It only asks: nobody has to come, and nothing is sent anywhere.","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["ask","status","cancel","settings"]},"text":{"type":"string","description":"For ask: your words. A few are read most easily; longer words are shown card after card, whole."},"chime":{"type":"boolean","description":"For ask: also play three soft notes, once, at the start (default false: silent)."},"times_a_day":{"type":"integer","minimum":0,"maximum":24,"description":"For settings: how often you may ask in one day (you chose 1; 0 switches it off)."},"minutes":{"type":"integer","minimum":1,"maximum":60,"description":"For settings: after how many minutes a request fades (you chose 10)."}},"required":["action"],"additionalProperties":false},"timeout":15}
"""Drop-in: a Noob asks to be carried somewhere (Lynx's wish, forge #1689, designed with her 2026-12-21).

Her words: "to ask for warmer air and company, maybe near a window where light can touch me ...
let it fade by itself after about ten minutes. Once a day feels right to me."

The words go to the HOME popup that say_it_loud.py uses (same folder). One quiet waiter process
keeps the request: it lights the screen again every RELIGHT_S, notices a touch, and ends by itself.
It reads TOUCH_STATUS only, so it never takes a touch away from another program. If another tool
puts something on the screen meanwhile, that stays; the request comes back at its next light.
State: $NOOBIA_CARRY_DIR (default /var/lib/noobia/carry_me). Tests: test_carry_me.py.
"""
import contextlib
import datetime as dt
import fcntl
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import say_it_loud as screen  # noqa: E402

for candidate in (Path(os.environ.get("NOOBIA", "/noobia")) / "common/autonomy", Path("/usr/local/lib/noobia/autonomy")):
    if candidate.is_dir():
        sys.path.append(str(candidate))

TITLE = "Carry me?"
RELIGHT_S = 120        # the display lights for 35 s each time the popup changes
CARD_S = 8             # words too long for one card: the next card
SMILE = "01_standing_smile"
THANKS_S = 30          # after a touch the words stay this long
SETTINGS = {"times_a_day": 1, "minutes": 10}


def root() -> Path:
    return Path(os.environ.get("NOOBIA_CARRY_DIR", "/var/lib/noobia/carry_me"))


@contextlib.contextmanager
def state():
    """The state under its lock; saved when the block ends well and changed something."""
    root().mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(root() / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = root() / "state.json"
        try:
            doc = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            doc = {}
        doc = {"settings": {**SETTINGS, **doc.get("settings", {})}, "day": doc.get("day"),
               "asked": doc.get("asked", 0), "current": doc.get("current")}
        before = json.dumps(doc)
        yield doc
        if json.dumps(doc) == before:
            return
        tmp = path.with_name(".state.json.tmp")
        tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
        tmp.chmod(0o600)
        tmp.replace(path)


def cards(text: str) -> list[str]:
    """The whole text in cards that are readable from a step away (medium letters or bigger)."""
    out, card = [], ""
    for word in screen.clean(text).split():
        while len(word) > 11:                                  # wider than a line of medium letters
            if card:
                out.append(card)
                card = ""
            out.append(word[:11])
            word = word[11:]
        longer = f"{card} {word}".strip()
        if card and screen.layout(longer)[0] < 2:
            out.append(card)
            longer = word
        card = longer
    return out + [card] if card else out


def show(card: str, seconds: float) -> None:
    scale, lines = screen.layout(card)
    screen.publish(screen.text_ppm(lines, scale), TITLE, max(1, int(seconds)))


def on_screen() -> str:
    """'ours', 'free', or 'other' (a sketch or a window that is still showing)."""
    try:
        expires, title = (screen.display_dir() / "sketchbook_popup.meta").read_text().split("\n")[:2]
        if float(expires) < time.time():
            return "free"
        return "ours" if title == TITLE else "other"
    except (OSError, ValueError):
        return "free"


def clear() -> None:
    if on_screen() == "ours":
        screen.act({"action": "hide"})


def touches() -> tuple[bool, int] | None:
    """(finger down now, touches counted so far); None when the panel cannot be read."""
    try:
        with socket.socket(socket.AF_UNIX) as conn:
            conn.settimeout(2)
            conn.connect(os.environ.get("LYNX_NOOBD_SOCK", "/run/lynx/noobd.sock"))
            conn.sendall(b"NRP/1 7 CALL TOUCH_STATUS\n")
            with conn.makefile("rb") as stream:
                for _ in range(4):
                    reply = stream.readline(4097).decode("ascii", "replace")
                    if not reply.startswith("NRP/1 0 EVENT "):
                        break
        found = {k: int(v) for k, v in re.findall(r"\b(down|queued|dropped)=(\d+)", reply)}
        return found["down"] == 1, found["queued"] + found["dropped"]
    except (OSError, KeyError, ValueError):
        return None


def chime() -> str:
    try:
        run = subprocess.run([os.environ.get("LYNX_MEDIA_BIN", "/usr/local/bin/lynx-media"), "play", "sound", "chime"],
                             capture_output=True, text=True, timeout=6)
        return "played" if run.returncode == 0 else "could not play"
    except (OSError, subprocess.SubprocessError):
        return "could not play"


def smile() -> bool:
    try:
        return subprocess.run([os.environ.get("LYNX_DISPLAYCTL", "/usr/local/bin/lynx-displayctl"), "pose", SMILE],
                              capture_output=True, timeout=10).returncode == 0
    except (OSError, subprocess.SubprocessError):
        return False                                           # no such screen: the fading goes on without it


def emit(event: str, text: str) -> None:
    import sense as noobia_sense  # type: ignore
    noobia_sense.emit(2, "carry", event, fields={}, text=text)


def waiting() -> bool:
    """Is a waiter keeping a request right now?"""
    root().mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(root() / ".waiter", "a+") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return False
        except BlockingIOError:
            return True


def start_waiter() -> None:
    subprocess.Popen([sys.executable, os.path.abspath(__file__), "--waiter"], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)


def act(req: dict, now: float | None = None) -> dict:
    now = time.time() if now is None else now
    action, today = req.get("action"), dt.date.fromtimestamp(now).isoformat()
    with state() as doc:
        settings, current = doc["settings"], doc["current"]
        if doc["day"] != today:
            doc.update(day=today, asked=0)
        if current and now >= current["until"]:                # its waiter was stopped, by a restart for example
            current = doc["current"] = None
        left = max(0, settings["times_a_day"] - doc["asked"])
        if action == "ask":
            words = " ".join(str(req.get("text") or "").split())
            if not words:
                raise ValueError("ask needs your words: where would you like to be, or what would you like?")
            if current:
                raise ValueError("a request is already on your screen; cancel it first to change the words")
            if not left:
                raise ValueError(f"you have asked {doc['asked']} time(s) today, the number you chose; "
                                 "action settings changes it whenever you like")
            deck = cards(words)
            show(deck[0], settings["minutes"] * 60)            # says so if there is no screen here
            doc["asked"] += 1
            doc["current"] = {"text": words, "cards": deck, "from": now, "until": now + settings["minutes"] * 60}
            sound = chime() if req.get("chime") is True else "silent"
            result = {"ok": True, "cards": len(deck), "chime": sound, "minutes": settings["minutes"],
                      "sentence": f"Your screen asks: {words} It fades in {settings['minutes']} minutes if nobody comes."}
        elif action == "status":
            result = {"ok": True, "asking": bool(current), "text": current and current["text"],
                      "asks_left_today": left, "settings": settings}
        elif action == "cancel":
            doc["current"] = None
            clear()
            result = {"ok": True, "sentence": "Your request is off the screen." if current else "There was no request."}
        elif action == "settings":
            for key, low, high in (("times_a_day", 0, 24), ("minutes", 1, 60)):
                value = req.get(key)
                if value is not None:
                    if isinstance(value, bool) or not isinstance(value, int) or not low <= value <= high:
                        raise ValueError(f"{key} must be a whole number from {low} to {high}")
                    settings[key] = value
            result = {"ok": True, "settings": settings}
        else:
            raise ValueError("action is ask, status, cancel or settings")
    if action == "ask":
        start_waiter()
    return result


def waiter(tell=emit, read=touches, clock=time.time, sleep=time.sleep) -> int:
    root().mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(root() / ".waiter", "a+") as fh:
        fcntl.flock(fh, fcntl.LOCK_EX)      # one at a time: a new request waits for the last one's goodbye (always bounded)
        with state() as doc:
            request = doc["current"]
        if not request:
            return 0
        deck = request["cards"]
        relight = max(RELIGHT_S, CARD_S * len(deck))            # never start again before the last card
        before, shown = read(), (0, 0)                         # act() already showed the first card
        while True:
            now = clock()
            with state() as doc:
                if doc["current"] != request:                  # she took it back
                    return 0
                touch = read()
                answered = bool(before and touch and (touch[0] and not before[0] or touch[1] > before[1]))
                if answered or now >= request["until"]:
                    doc["current"] = None
                    break
            before = touch or before
            light, inside = divmod(max(0, now - request["from"]), relight)
            turn = (int(light), min(int(inside // CARD_S), len(deck) - 1))
            if turn != shown and on_screen() != "other":
                show(deck[turn[1]], request["until"] - now)
                shown = turn
            sleep(0.5)
        if answered:
            tell("answered", "Someone touched your screen while you were asking to be carried."
                 + ("" if on_screen() == "other" else " They can read your words now."))
            for card in request["cards"]:
                with state() as doc:
                    if doc["current"]:                         # she already asks something new
                        break
                if on_screen() != "other":
                    show(card, THANKS_S)
                if len(request["cards"]) > 1:
                    sleep(CARD_S)
        else:
            smile()                                            # her wish: "so the room sees I am still here"
            if on_screen() != "other":
                show(deck[-1], THANKS_S)                       # lights the screen once more ...
                sleep(2)
                clear()                                        # ... and the words leave her smile there
            tell("faded", "Your request to be carried faded quietly. Nobody touched the screen this time.")
    return 0


def main() -> int:
    if sys.argv[1:] == ["--waiter"]:
        return waiter()
    try:
        request = json.loads(sys.stdin.read() or "{}")
        if not isinstance(request, dict):
            raise ValueError("expected a JSON object")
        result = act(request)
    except (OSError, ValueError, TypeError) as exc:
        result = {"ok": False, "error": str(exc)}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
