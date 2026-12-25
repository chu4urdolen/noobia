"""A camera that looks by itself, for any Noob with a camera (Tom, 25 December 2026: "just like Lynx's").

The Noob brings two things: look() -> the picture as JPEG bytes, kept in memory only, and show_sign(bool) -> whether the people in the room can
see that the eye is open. This file holds the rules, the same for everybody:
  * closed until the Noob opens it, closed again after every start of the machine and when the chosen time is over;
  * a look at most once a minute; without the visible sign no look at all;
  * the picture goes to Nexus's detector and nowhere else, and is forgotten; what remains is the names of things ("cup", "person"), never who;
  * a line is written only when something is there that was not seen in the last SEEN_WINDOW_S. The same view again says nothing.

The choice lives in one file, written by choose() and read before every look: {"boot": "...", "until": 1798140000, "every_s": 60}
"""
from __future__ import annotations

import fcntl
import json
import os
from pathlib import Path
import time
from urllib.request import Request, urlopen

BOOT_ID = Path('/proc/sys/kernel/random/boot_id')
NEXUS = os.environ.get('NOOBIA_DETECT_URL', 'http://192.168.100.106:5050/detect')
SHORTEST_S = 60
LONGEST_OPEN_MIN = 12 * 60
SEEN_WINDOW_S = 300.0       # as Lynx: a thing gone for five minutes is new again
SURE = 0.5
MAX_FAILURES = 3


class Busy(RuntimeError):
    """Somebody else is using the camera at this moment."""


class only_one:
    """One user of the camera at a time. wait_s=0: give way at once, so that an intentional look always comes first."""
    def __init__(self, path, wait_s=0.0):
        self.path, self.wait_s = Path(path), wait_s

    def __enter__(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.file = open(self.path, 'w')
        end = time.monotonic() + self.wait_s
        while True:
            try:
                fcntl.flock(self.file, fcntl.LOCK_EX | fcntl.LOCK_NB)
                return self
            except OSError:
                if time.monotonic() >= end:
                    self.file.close()
                    raise Busy('the camera is in use') from None
                time.sleep(0.2)

    def __exit__(self, *_):
        self.file.close()


def boot():
    return BOOT_ID.read_text().strip()


def choose(path, minutes, every_minutes=1, now=None):
    """Open the eye for this many minutes, or close it with minutes=0."""
    path = Path(path)
    if not minutes:
        path.unlink(missing_ok=True)
        return None
    if not 0 < minutes <= LONGEST_OPEN_MIN or not SHORTEST_S <= every_minutes * 60 <= 3600:
        raise ValueError(f'minutes is 1 to {LONGEST_OPEN_MIN}, every_minutes 1 to 60')
    choice = {'boot': boot(), 'until': (time.time() if now is None else now) + minutes * 60, 'every_s': int(every_minutes * 60)}
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + '.new')
    temporary.write_text(json.dumps(choice))
    os.replace(temporary, path)
    return choice


def opened(path, stops=(), now=None):
    """The choice while the eye is open, else None. A broken file, another start, a stop file or the end of the time: closed."""
    now = time.time() if now is None else now
    try:
        if any(Path(stop).exists() for stop in stops):
            return None
        choice = json.loads(Path(path).read_text())
        good = choice['boot'] == boot() and now < choice['until'] <= now + LONGEST_OPEN_MIN * 60 + 5 and choice['every_s'] >= SHORTEST_S
        return choice if good else None
    except (OSError, ValueError, KeyError, TypeError):
        return None


def names(picture, url=NEXUS, opener=urlopen, timeout=20):
    """What Nexus recognises in the picture: {"cup": 0.91}, the surest of each kind."""
    request = Request(url, data=picture, headers={'Content-Type': 'image/jpeg'}, method='POST')
    with opener(request, timeout=timeout) as answer:
        objects = json.loads(answer.read())['objects']
    found = {}
    for thing in objects:
        label, sure = ''.join(c if c.isalnum() else '_' for c in str(thing['label']).lower()), float(thing['confidence'])
        if sure >= SURE:
            found[label] = max(sure, found.get(label, 0))
    return found


class Eye:
    def __init__(self, choice, look, show_sign, emit, cam='eye', stops=(), detect=names):
        self.choice, self.look, self.show_sign, self.emit, self.cam, self.stops, self.detect = choice, look, show_sign, emit, cam, stops, detect
        self.seen, self.next, self.failures, self.told, self.broken = {}, 0.0, 0, False, None

    def close(self):
        self.show_sign(False)
        self.seen, self.next, self.failures, self.told, self.broken = {}, 0.0, 0, False, None

    def step(self, now=None):
        """Call it about once a second. Returns what happened, for the program's own log; never what was seen."""
        now = time.time() if now is None else now
        choice = opened(self.choice, self.stops, now)
        if not choice:
            self.close()
            return 'closed'
        if self.broken == choice['until']:      # it failed three times; opening it again gives it a new chance
            self.show_sign(False)
            return 'broken'
        if not self.show_sign(True):
            return self.failed(choice, 'the sign that tells people the eye is open cannot be shown')
        if now < self.next:
            return 'waiting'
        self.next = now + choice['every_s']
        try:
            picture = self.look()
        except Busy:
            return 'busy'
        except Exception as error:
            return self.failed(choice, f'the camera did not answer: {error}')
        if not opened(self.choice, self.stops):             # closed while the picture was taken: it is not looked at
            self.close()
            return 'closed'
        try:
            found = self.detect(picture)
        except Exception as error:              # Nexus or the network, not the eye: wait quietly
            return f'nexus: {type(error).__name__}'
        self.failures = 0
        if not opened(self.choice, self.stops):
            self.close()
            return 'closed'
        new = [name for name in found if now - self.seen.get(name, -1e12) >= SEEN_WINDOW_S]
        self.seen.update(dict.fromkeys(found, now))
        if new:
            self.emit(1, 'camera', 'objects.seen', {'cam': self.cam, 'n': len(found)}, '/'.join(f'{n}({s:.2f})' for n, s in found.items()))
        return 'looked'

    def failed(self, choice, why):
        self.next = max(self.next, 0.0)
        self.failures += 1
        if self.failures >= MAX_FAILURES:
            self.broken = choice['until']
            self.show_sign(False)
            if not self.told:
                self.told = True
                self.emit(1, 'camera', 'unavailable', {'cam': self.cam}, 'the camera does not answer; it rests until the eye is opened again')
        return why
