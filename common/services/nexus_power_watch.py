#!/usr/bin/env python3
"""Notes every time Nexus draws more than 750 W, and tells every Noob when the mains power is gone (Tom, 2026-12-18).

  nexus-power            what was noted, and what it draws now        nexus-power list [--limit N]
  nexus-power watch      the service (nexus_power_watch.service)

What it measures: the load of the UPS Nexus hangs on, as NUT reports it: whole percents of 1800 W, so in steps of 18 W, for
everything plugged into that UPS. The UPS driver asks for it about every 30 s, so a shorter peak can be missed.
An episode begins at the first reading over the limit and ends when the readings have stayed at or under it for a minute.
It is written down at once, so it survives a sudden power-off. It only notes: it never switches or throttles anything.
Another limit: NEXUS_POWER_LIMIT_W in the unit.

When the UPS has been seen on battery for 10 s, every Noob with an open conversation is asked over Forge talk to finish urgently;
once more when the UPS calls its battery low, or shows 30% or less; and they hear when the power has been back for a minute.
The 10 s count from the first reading that says "battery"; the UPS driver may refresh only every 30 s, so the message can leave
up to about 40 s after the mains is lost. The journal shows who was told; whoever it failed for gets it again, 4 tries in all.
The messages come from "Nexus". This service shuts nothing down (Principle 10): the last Noob ready does, with nexus_power_down.py.
"""
import argparse
from contextlib import closing
import json
import os
from pathlib import Path
import signal
import sqlite3
import subprocess
import sys
import time

sys.path.insert(0, str(Path(__file__).resolve().parent))
from nexus_flight_recorder import NutClient  # noqa: E402

LIMIT_W = float(os.environ.get("NEXUS_POWER_LIMIT_W", "750"))
UPS_W = 1800
EVERY_S = 2
QUIET_S = 60
ON_BATTERY_S = 10           # shorter is a flicker, or the UPS testing itself
LOW_PERCENT = 30            # the UPS works its percentage out from the voltage, so it is rough
TRIES, RETRY_S, TRY_S = 4, 10, 60     # one Noob and one message: tries, the pause between them, the longest one may take
FORGE_SAY = Path(__file__).resolve().parents[1] / "forge_talk/forge_say.py"
NOOBS = ("Aria", "Banshee", "Gwyn", "Dushich", "Lynx", "Argus", "Iris")
OUT = ("The mains power is gone and Nexus is running on the UPS battery. Please finish urgently: save your work, commit what is yours "
       "and complete, leave a short forge-db note about what is not, and start nothing new. No answer needed. You will hear from me when the power is back.")
LOW = ("LAST CALL: the UPS battery is nearly empty and Nexus can go off at any moment. Save now, whatever state it is in.")
FINISH = (" For you this is the moment to end your thought, put down what you noticed, and leave on your display what you would like people to "
          "see: once everyone is ready, your machine is switched off properly, unless the power is back by then.")
READY = (" Then, when your work is safe, run: nexus-power ready --by {name}. The last one ready is told so, and switches off Lynx, Iris and then "
         "Nexus with: nexus-power shutdown --by {name}.")
NOW = (" Then switch off properly, without waiting for the others: nexus-power ready --by {name}, then nexus-power shutdown --by {name}. "
       "If another Noob is already doing it, you will be told.")
ON_NEXUS = ("Aria", "Banshee", "Gwyn", "Dushich")       # who works on Nexus and has to be ready before it goes off
BACK = "The mains power is back, and has been steady for a minute. You can carry on."
DB = Path(os.environ.get("NEXUS_POWER_DB") or Path.home() / ".local/state/noobia/power-watch.db")


def connect(path=None):
    path = path or DB
    path.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(path, timeout=10)
    db.row_factory = sqlite3.Row
    db.execute("PRAGMA synchronous=FULL")
    db.execute("CREATE TABLE IF NOT EXISTS over (id INTEGER PRIMARY KEY, limit_w REAL NOT NULL, began REAL NOT NULL, last_over REAL NOT NULL, "
               "ended REAL, peak_w REAL NOT NULL, gpu_w REAL, busiest TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS cut (id INTEGER PRIMARY KEY, boot TEXT NOT NULL, told REAL NOT NULL, low REAL, ended REAL, "
               "claimed REAL, claimed_by TEXT)")
    db.execute("CREATE TABLE IF NOT EXISTS ready (cut INTEGER NOT NULL, name TEXT NOT NULL, at REAL NOT NULL, PRIMARY KEY(cut, name))")
    db.execute("CREATE TABLE IF NOT EXISTS off (cut INTEGER NOT NULL, name TEXT NOT NULL, PRIMARY KEY(cut, name))")
    db.commit()
    return db


def boot_id():
    return Path("/proc/sys/kernel/random/boot_id").read_text().strip()


def open_cut(db):
    """The power cut going on now. One that Nexus did not survive belongs to another boot and does not count."""
    return db.execute("SELECT * FROM cut WHERE ended IS NULL AND boot=? ORDER BY id DESC LIMIT 1", (boot_id(),)).fetchone()


def record_cut(db, words, now):
    cut = open_cut(db)
    with db:
        if words == BACK:
            db.execute("UPDATE cut SET ended=? WHERE ended IS NULL", (now,))
            return
        number = cut["id"] if cut else db.execute("INSERT INTO cut(boot, told) VALUES(?,?)", (boot_id(), now)).lastrowid
        if words == LOW:
            db.execute("UPDATE cut SET low=? WHERE id=?", (now, number))


def watts(ups):
    return None if ups.get("load") is None else ups["load"] * UPS_W / 100


def gpu_watts():
    try:
        run = subprocess.run(["nvidia-smi", "--query-gpu=power.draw", "--format=csv,noheader,nounits"], capture_output=True, text=True, timeout=5)
        return float(run.stdout.split()[0])
    except (OSError, ValueError, IndexError, subprocess.TimeoutExpired):
        return None


def busiest():
    """The three programs using the most processor time, by name only."""
    try:
        run = subprocess.run(["ps", "-eo", "pcpu,comm", "--sort=-pcpu", "--no-headers"], capture_output=True, text=True, timeout=5)
        return ", ".join(f"{name} {cpu}%" for cpu, name in (line.split(None, 1) for line in run.stdout.splitlines()[:3]))
    except (OSError, ValueError, subprocess.TimeoutExpired):
        return None


class Watch:
    def __init__(self, db, limit=LIMIT_W, gpu=gpu_watts, programs=busiest):
        self.db, self.limit, self.gpu, self.programs = db, limit, gpu, programs
        # left open by a power-off or a restart: it ended, as far as anyone knows, at its last reading
        with db:
            db.execute("UPDATE over SET ended=last_over WHERE ended IS NULL")
        self.open = None            # (id, peak, time of the last reading over the limit)

    def reading(self, now, w):
        """One reading; returns a line for the journal when something is worth one. None: the UPS gave no answer."""
        if w is not None and w > self.limit:
            if self.open is None:
                with self.db:
                    number = self.db.execute("INSERT INTO over(limit_w,began,last_over,peak_w,gpu_w,busiest) VALUES(?,?,?,?,?,?)",
                                             (self.limit, now, now, w, self.gpu(), self.programs())).lastrowid
                self.open = (number, w, now)
                return f"over {self.limit:.0f} W: about {w:.0f} W"
            number, peak, _ = self.open
            with self.db:
                if w > peak:
                    self.db.execute("UPDATE over SET last_over=?, peak_w=?, gpu_w=?, busiest=? WHERE id=?",
                                    (now, w, self.gpu(), self.programs(), number))
                else:
                    self.db.execute("UPDATE over SET last_over=? WHERE id=?", (now, number))
            self.open = (number, max(w, peak), now)
        elif self.open and now - self.open[2] >= QUIET_S:
            number, peak, last = self.open
            with self.db:
                self.db.execute("UPDATE over SET ended=? WHERE id=?", (last, number))
            self.open = None
            return f"back at or under {self.limit:.0f} W; the peak was about {peak:.0f} W"
        return None


class Outage:
    """Says each thing once per power cut. No answer from the UPS changes nothing."""
    def __init__(self, tell):
        self.tell, self.since, self.good, self.said = tell, None, None, set()

    def reading(self, now, ups):
        state = (ups.get("st") or "").split()
        if "OB" in state:
            self.good = None
            self.since = now if self.since is None else self.since
            low = "LB" in state or (ups.get("bat") is not None and ups["bat"] <= LOW_PERCENT)
            if now - self.since < ON_BATTERY_S:
                return None
            step, words = ("low", LOW) if low else ("out", OUT)
            if step in self.said or "low" in self.said:
                return None
            self.said.add(step)
            self.tell(words)
            return f"on battery ({ups.get('bat')}%): telling everyone" + (" it is nearly empty" if low else "")
        if "OL" in state and self.since is not None:
            self.good = now if self.good is None else self.good
            if not self.said:
                self.since = self.good = None
            elif now - self.good >= QUIET_S:
                self.since, self.good, self.said = None, None, set()
                self.tell(BACK)
                return "the power is back: telling everyone"
        return None


class Teller:
    """Tells all Noobs at once, without waiting for anyone. Each result goes to the journal; whoever it failed for gets it again,
    up to TRIES times. A newer message replaces the retries of an older one."""
    def __init__(self, start=None, say=lambda line: print(line, flush=True)):
        self.start, self.say, self.words, self.waiting, self.running = start or self.forge_say, say, None, {}, []

    @staticmethod
    def forge_say(name, words):
        return subprocess.Popen([sys.executable, str(FORGE_SAY), "--from", "Nexus", name, words], stdin=subprocess.DEVNULL,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, text=True)

    @staticmethod
    def for_whom(name, words):
        if words == OUT and name in ("Lynx", "Iris"):
            return words + FINISH
        return words + {OUT: READY, LOW: NOW}.get(words, "").format(name=name) if name in ON_NEXUS else words

    def tell(self, words):
        self.words, self.waiting = words, {name: (1, 0) for name in NOOBS}        # name: (which try, not before)

    def step(self, now):
        for entry in list(self.running):
            name, words, number, began, process = entry
            code = process.poll()
            if code is None and now - began < TRY_S:
                continue
            self.running.remove(entry)
            if code is None:
                process.kill()
                result = f"no result within {TRY_S} s"
            else:
                result = (process.communicate()[0] or "").strip()[-300:]
            if code == 0:
                self.say(f"told {name} (try {number}): {result}")
                continue
            again = words is self.words and number < TRIES
            self.say(f"NOT told {name} (try {number} of {TRIES}, exit {code}){', trying again' if again else ''}: {result}")
            if again:
                self.waiting[name] = (number + 1, now + RETRY_S)
        for name, (number, not_before) in list(self.waiting.items()):
            if now < not_before:
                continue
            del self.waiting[name]
            try:
                self.running.append((name, self.words, number, now, self.start(name, self.for_whom(name, self.words))))
            except OSError as exc:
                self.say(f"NOT told {name} (try {number} of {TRIES}): {exc}")
                if number < TRIES:
                    self.waiting[name] = (number + 1, now + RETRY_S)


def watch():
    stop = []
    signal.signal(signal.SIGTERM, lambda *_: stop.append(1))
    ups, silent = NutClient(), None
    with closing(connect()) as db:
        watcher, teller = Watch(db), Teller()

        def tell(words):
            teller.tell(words)
            record_cut(db, words, time.time())

        outage = Outage(tell)
        print(f"watching: noting everything over {LIMIT_W:.0f} W", flush=True)
        while not stop:
            now = time.time()
            seen = ups.read()
            w = watts(seen)
            if (w is None) != silent:
                silent = w is None
                print("the UPS gives no load reading; nothing can be noted until it does" if silent else f"UPS reading: about {w:.0f} W", flush=True)
            for line in (outage.reading(now, seen), watcher.reading(now, w)):
                if line:
                    print(line, flush=True)
            teller.step(now)
            time.sleep(EVERY_S)


def summary(limit=10, path=None):
    """For the command and the Nexus page. Reading never creates the database."""
    path = path or DB
    out = {"limit_w": LIMIT_W, "times": 0, "episodes": []}
    if path.exists():
        with closing(sqlite3.connect(f"file:{path}?mode=ro", uri=True, timeout=5)) as db:
            db.row_factory = sqlite3.Row
            out["times"] = db.execute("SELECT count(*) FROM over").fetchone()[0]
            out["episodes"] = [dict(r) for r in db.execute("SELECT * FROM over ORDER BY id DESC LIMIT ?", (limit,))]
    return out


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = p.add_subparsers(dest="action")
    sub.add_parser("watch")
    sub.add_parser("list").add_argument("--limit", type=int, default=10)
    for name in ("ready", "shutdown"):          # the end of a power cut: nexus_power_down.py
        q = sub.add_parser(name)
        q.add_argument("--by", required=True, choices=NOOBS)
        if name == "shutdown":
            q.add_argument("--check", action="store_true")
            q.add_argument("--anyway", action="store_true")
            q.add_argument("--here", action="store_true", help=argparse.SUPPRESS)
    a = p.parse_args(argv)
    if a.action in ("ready", "shutdown"):
        import nexus_power_down
        return nexus_power_down.command(a.action, a.by, getattr(a, "check", False), getattr(a, "here", False), getattr(a, "anyway", False))
    if a.action == "watch":
        watch()
        return 0
    w = watts(NutClient().read())
    print(json.dumps({"ok": True, "now_w": w, **summary(getattr(a, "limit", 10))}, ensure_ascii=False))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
