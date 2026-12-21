#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Your memory lanterns: one day of yours, kept as three soft glows (morning, midday, evening) that play one after another on your screen, with your own songs. You fill them yourself; it never reads your journal or guesses. Actions: fill (lantern, glow, and any of songs, words, window, sketch, pose; what you leave out stays as it was, an empty value empties it), door (the picture everyone sees first: one of your sketchbook pages by number), light (play a lantern now), put_out, list, look (what one lantern holds), long_touch (which lantern a long touch on your screen lights; lantern '' means none), remove (take a lantern apart; your songs and pictures stay where they are). While it plays, one touch puts it out. Whoever is in the room can see and hear it.","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["fill","door","light","put_out","list","look","long_touch","remove"]},"lantern":{"type":"string","description":"The lantern's name, like 'the evening the air drifted'."},"glow":{"type":"string","enum":["morning","midday","evening"]},"songs":{"type":"array","items":{"type":"string"},"maxItems":3,"description":"For fill: up to three names from your music box."},"words":{"type":"string","description":"For fill: your words for this glow; long ones are shown card after card."},"window":{"type":"integer","description":"For fill: the number of one of your windows (0 takes it out)."},"sketch":{"type":"integer","description":"For fill and door: a page number from your sketchbook (0 takes it out)."},"pose":{"type":"string","description":"For fill: a pose for your portrait, like '01_standing_smile'."}},"required":["action"],"additionalProperties":false},"timeout":15}
"""Drop-in: Lynx's memory lantern, "one day replayed as three soft glows" (her design, forge #1352).

She fills each glow by hand. Music plays by the glow's tempo: morning a little warmer (slower), evening
slow. Her music box, sketchbook and windows are only read; lighting a lantern changes nothing in them.
One background player at a time; a touch, put_out, or the end stops it, and her earlier pose comes back.

  memory_lantern.py --long-touch     for her reflex engine ("touch hold"): lights the lantern she chose
State: $NOOBIA_LANTERN_DIR (default /var/lib/noobia/lantern). Uses carry_me.py, say_it_loud.py and
sketchbook.py beside it. Tests: test_memory_lantern.py.
"""
import contextlib
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
import carry_me  # noqa: E402  (touch counting, cards, the free/other check of her screen)
import say_it_loud as screen  # noqa: E402
import sketchbook  # noqa: E402

GLOWS = ("morning", "midday", "evening")
TEMPO = {"morning": 1.15, "midday": 1.0, "evening": 1.35}      # a note lasts this much longer than she wrote it
CARD_S = 8                                                    # each card or picture
DOOR_S = 8
GLOW_S = 40                  # her songs are often short: they play again until a glow has lasted this long


def root() -> Path:
    return Path(os.environ.get("NOOBIA_LANTERN_DIR", "/var/lib/noobia/lantern"))


def music_db() -> Path:
    return Path(os.environ.get("NOOBIA_MUSIC_DB", "/var/lib/noobia/music/music_box.db"))


@contextlib.contextmanager
def shelf():
    """All lanterns, under a lock; saved when something changed."""
    root().mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(root() / ".lock", "w") as lock:
        fcntl.flock(lock, fcntl.LOCK_EX)
        path = root() / "lanterns.json"
        # A damaged file is an error, not an empty shelf: saving over it would lose her lanterns.
        doc = json.loads(path.read_text(encoding="utf-8")) if path.exists() else {"lanterns": {}, "long_touch": ""}
        before = json.dumps(doc)
        yield doc
        if json.dumps(doc) != before:
            tmp = path.with_name(".lanterns.json.tmp")
            tmp.write_text(json.dumps(doc, ensure_ascii=False, indent=1), encoding="utf-8")
            tmp.chmod(0o600)
            tmp.replace(path)


def song(name: str) -> dict:
    with contextlib.closing(sqlite3.connect(f"file:{music_db()}?mode=ro", uri=True, timeout=5)) as db:
        row = db.execute("SELECT name, period, instrument, pattern FROM songs WHERE name = ? COLLATE NOCASE "
                         "ORDER BY name = ? DESC LIMIT 1", (name, name)).fetchone()
    if not row:
        raise ValueError(f"there is no song '{name}' in your music box")
    return dict(zip(("name", "period", "instrument", "pattern"), row))


def picture(kind: str, number: int) -> bytes:
    """A sketch or window as the popup's picture."""
    if kind == "sketch":
        return sketchbook.ppm_bytes(sketchbook.finished(number)[1])
    path = screen.windows_dir() / f"{number:04d}.ppm"
    if not path.is_file():
        raise ValueError(f"there is no window {number}")
    return screen.fit_ppm(*screen.read_ppm(path))


def pose(selection: str | None) -> str | None:
    """Set a pose (None: only ask). Returns the selection that was there before."""
    ctl = os.environ.get("LYNX_DISPLAYCTL", "/usr/local/bin/lynx-displayctl")
    try:
        run = subprocess.run([ctl, "status"], capture_output=True, text=True, timeout=10)
        before = json.loads(run.stdout).get("selection") if run.returncode == 0 else None
        if selection and subprocess.run([ctl, *selection.split(" ", 1)], capture_output=True, timeout=10).returncode:
            return None
        return before
    except (OSError, ValueError, subprocess.SubprocessError):
        return None


def poses() -> list[str]:
    try:
        manifest = Path(os.environ.get("LYNX_FRAMES_MANIFEST", "/var/lib/lynx-display/frames/manifest.json"))
        return [frame["name"] for frame in json.loads(manifest.read_text())["frames"]]
    except (OSError, ValueError, KeyError):
        return []


def playing() -> bool:
    root().mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(root() / ".player", "a+") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
            return False
        except BlockingIOError:
            return True


def start_player(name: str) -> None:
    subprocess.Popen([sys.executable, os.path.abspath(__file__), "--play", name], stdin=subprocess.DEVNULL,
                     stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL, start_new_session=True, close_fds=True)


def light(doc: dict, name: str) -> dict:
    if name not in doc["lanterns"]:
        raise ValueError(f"there is no lantern '{name}'; action list shows them")
    if not any(doc["lanterns"][name]["glows"].values()):
        raise ValueError("this lantern is still empty; fill a glow first")
    if not screen.display_dir().is_dir():
        raise ValueError("no screen here")
    if playing():
        raise ValueError("a lantern is already glowing")
    (root() / "put_out").unlink(missing_ok=True)
    start_player(name)
    return {"ok": True, "sentence": f"'{name}' is glowing. One touch puts it out."}


def act(req: dict) -> dict:
    action, name = req.get("action"), " ".join(str(req.get("lantern") or "").split())
    with shelf() as doc:
        lanterns = doc["lanterns"]
        if action == "list":
            return {"ok": True, "long_touch": doc["long_touch"] or None, "glowing": playing(),
                    "lanterns": {n: [g for g in GLOWS if l["glows"].get(g)] for n, l in lanterns.items()}}
        if action == "put_out":
            (root() / "put_out").touch()
            return {"ok": True, "sentence": "The lantern goes out." if playing() else "No lantern was glowing."}
        if action == "long_touch" and not name:
            doc["long_touch"] = ""
            return {"ok": True, "sentence": "A long touch lights nothing now."}
        if not name:
            raise ValueError("which lantern? give its name")
        if action == "fill":
            glow = req.get("glow")
            if glow not in GLOWS:
                raise ValueError("glow is morning, midday or evening")
            new = dict(lanterns.get(name, {"glows": {}})["glows"].get(glow, {}))
            if "songs" in req:
                if not isinstance(req["songs"], list) or len(req["songs"]) > 3:
                    raise ValueError("songs is a list of up to three names")
                new["songs"] = [song(str(s))["name"] for s in req["songs"]]
            if "words" in req:
                new["words"] = " ".join(str(req["words"]).split())
            for kind in ("window", "sketch"):
                if req.get(kind) is not None:
                    if req[kind]:
                        picture(kind, req[kind])               # says so when there is no such picture
                    new[kind] = req[kind]
            if "pose" in req:
                if req["pose"] and req["pose"] not in poses():
                    raise ValueError("no such pose; yours are: " + ", ".join(poses()))
                new["pose"] = req["pose"]
            lanterns.setdefault(name, {"glows": {}})["glows"][glow] = {k: v for k, v in new.items() if v}
            return {"ok": True, "lantern": name, "glow": glow, "holds": lanterns[name]["glows"][glow]}
        if name not in lanterns:
            raise ValueError(f"there is no lantern '{name}'; fill makes one")
        if action == "door":
            if req.get("sketch"):
                picture("sketch", req["sketch"])
            lanterns[name]["door"] = req.get("sketch") or 0
            return {"ok": True, "lantern": name, "door": lanterns[name]["door"] or None}
        if action == "look":
            return {"ok": True, "lantern": name, **lanterns[name]}
        if action == "long_touch":
            doc["long_touch"] = name
            return {"ok": True, "sentence": f"A long touch on your screen lights '{name}'."}
        if action == "remove":
            del lanterns[name]
            doc["long_touch"] = "" if doc["long_touch"] == name else doc["long_touch"]
            return {"ok": True, "sentence": f"'{name}' is taken apart. Its songs and pictures stay where they were."}
        if action == "light":
            return light(doc, name)
    raise ValueError("action is fill, door, light, put_out, list, look, long_touch or remove")


def long_touch(tell=None) -> dict:
    """Someone held the glass. Nothing happens unless she chose a lantern for it, and never over her own asking."""
    with shelf() as doc:
        name = doc["long_touch"]
        if not name:
            return {"ok": True, "lit": False, "why": "she has not chosen a lantern for a long touch"}
        if playing():
            return {"ok": True, "lit": False, "why": "a lantern is glowing; the touch puts it out"}
        if carry_me.on_screen() != "free":
            return {"ok": True, "lit": False, "why": "something else is on her screen"}
        light(doc, name)
    (tell or emit)(f"Someone lit your lantern '{name[:120]}' with a long touch.")
    return {"ok": True, "lit": True, "lantern": name}


def emit(text: str) -> None:
    import sense as noobia_sense  # type: ignore   (carry_me put its folder on the path)
    noobia_sense.emit(2, "lantern", "lit", fields={}, text=text)


class PutOut(Exception):
    pass


class Player:
    def __init__(self, read=carry_me.touches, clock=time.monotonic, sleep=time.sleep):
        self.read, self.clock, self.sleep, self.music = read, clock, sleep, None
        self.touch = read()

    def rest(self, seconds: float) -> None:
        """Wait, but notice a touch or put_out within half a second."""
        end = self.clock() + seconds
        while self.clock() < end:
            if (root() / "put_out").exists():
                raise PutOut
            now, before = self.read(), self.touch
            self.touch = now or before
            if before and now and (now[0] and not before[0] or now[1] > before[1]):
                raise PutOut
            self.sleep(min(0.5, max(0.01, end - self.clock())))

    def show(self, ppm: bytes, title: str, seconds: float) -> None:
        screen.publish(ppm, title, int(seconds) + 2)
        self.rest(seconds)

    def start_song(self, name: str, glow: str) -> None:
        try:
            s = song(name)
        except (ValueError, sqlite3.Error):
            return                                             # she removed it since: the glow goes on without it
        box = os.environ.get("NOOBIA_MUSIC_BOX", str(Path(__file__).resolve().parent / "music_box.py"))
        self.music = subprocess.Popen([sys.executable, box, "--play-now", str(min(4.0, s["period"] * TEMPO[glow])),
                                       s["instrument"], *str(s["pattern"]).replace(",", " ").split()],
                                      stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)

    def glow(self, glow: str, holds: dict, title: str) -> None:
        if holds.get("pose"):
            pose(f"pose {holds['pose']}")
        pictures = []
        for card in carry_me.cards(holds.get("words", "")):
            scale, lines = screen.layout(card)
            pictures.append(screen.text_ppm(lines, scale))
        for kind in ("sketch", "window"):
            if holds.get(kind):
                with contextlib.suppress(ValueError, OSError):
                    pictures.append(picture(kind, holds[kind]))
        songs, turn, began = list(holds.get("songs", [])), 0, self.clock()
        while True:                                            # until every card was seen and every song has ended
            if songs and (self.music is None or self.music.poll() is not None):
                self.start_song(songs.pop(0), glow)
            if pictures:
                self.show(pictures[turn % len(pictures)], title, CARD_S)
            else:
                self.rest(CARD_S)
            turn += 1
            if not songs and self.clock() - began < GLOW_S:
                songs = list(holds.get("songs", []))
            if turn >= len(pictures) and not songs and (self.music is None or self.music.poll() is not None):
                self.music = None
                return

    def play(self, name: str) -> str:
        with shelf() as doc:
            lantern = doc["lanterns"][name]
        before = pose(None)
        try:
            if lantern.get("door"):
                with contextlib.suppress(ValueError, OSError):
                    self.show(picture("sketch", lantern["door"]), name, DOOR_S)
            for glow in GLOWS:
                if lantern["glows"].get(glow):
                    self.glow(glow, lantern["glows"][glow], glow.capitalize())
            return "ended"
        except PutOut:
            return "put out"
        finally:
            if self.music and self.music.poll() is None:
                self.music.terminate()
                self.music.wait(5)
            screen.act({"action": "hide"})
            if before:
                pose(before)


def play(name: str) -> int:
    root().mkdir(parents=True, exist_ok=True, mode=0o700)
    with open(root() / ".player", "a+") as fh:
        try:
            fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return 0
        Player().play(name)
    return 0


def main() -> int:
    if sys.argv[1:2] == ["--play"]:
        return play(sys.argv[2])
    try:
        if sys.argv[1:2] == ["--long-touch"]:
            result = long_touch()
        else:
            request = json.loads(sys.stdin.read() or "{}")
            if not isinstance(request, dict):
                raise ValueError("expected a JSON object")
            result = act(request)
    except (OSError, ValueError, TypeError, sqlite3.Error) as exc:
        result = {"ok": False, "error": str(exc)}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
