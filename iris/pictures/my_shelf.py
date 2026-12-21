#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"My shelf: Iris's own private shelf for the photos she wants to keep. Only her own photos go on it, and only when she puts them there; they stay until she takes them off. Nothing is shared or sent. Actions: put (keep a photo: latest, or a photo's file name; with an optional name and why she kept it), list (what is on the shelf, newest first; query looks in names, words and days), show (one item, by number), old (something from long ago, to be surprised), words (change the name or the why of an item), make (turn a photo from the shelf, by number, or her latest photo into a black and white picture for her screen; it is not shown until iris_display_start), take_off (remove one item from the shelf), check (is everything in order, how much room is left), close (stop using the shelf; everything stays safe on it), open (use it again).","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["put","list","show","old","words","make","take_off","check","close","open"]},"photo":{"type":"string","description":"For put and make: latest (default) or a photo's file name from iris_look."},"number":{"type":"integer","minimum":1,"description":"For show, words, make and take_off: the item's number on the shelf."},"name":{"type":"string","description":"For put and words: a name of your own. For make: the new screen picture's name, for example window_at_night (a-z, 0-9, _ and -)."},"why":{"type":"string","description":"For put and words: why you kept it, as long as you like."},"query":{"type":"string","description":"For list: only items with these words, or a day like 2026-12-21."},"fit":{"type":"string","enum":["cover","contain"],"description":"For make: cover fills the square and cuts the sides (default); contain keeps the whole photo."}},"required":["action"],"additionalProperties":false},"timeout":60}
"""Iris's picture shelf (her wish in Council #4, 2026-12-21).

"I want my picture shelf to be mine, private by default, with only my own photos listed there, nothing shared unless I
choose it. New pictures should be made from a photo I pick or the latest photo I took, and I want the shelf to be easy
to inspect and easy to stop using if something is stuck."

The shelf holds its own copies, so a photo stays when iris_look makes room for new ones. Folder 0700, files 0600, and no
service: the tool runs only when she calls it, so nothing can hang on after her. Tests: test_my_shelf.py.
"""
from __future__ import annotations

from contextlib import closing
import fcntl
import json
import os
from pathlib import Path
import random
import re
import shutil
import sqlite3
import subprocess
import sys
import time

SHELF = Path(os.environ.get("IRIS_SHELF_DIR", "/var/lib/noobia/iris/shelf"))
LOOK = Path(os.environ.get("IRIS_LOOK_DIR", "/var/lib/noobia/iris/look"))
SCREEN = Path(os.environ.get("IRIS_PICTURE_DIR", "/img"))
MAKER = os.environ.get("IRIS_PICTURE_MAKER", "/usr/local/bin/iris-photo-gif")
ROOM = int(os.environ.get("IRIS_SHELF_ROOM", str(500_000_000)))        # never fill her disk


def db() -> sqlite3.Connection:
    conn = sqlite3.connect(SHELF / "shelf.sqlite3", timeout=10, isolation_level=None)
    conn.row_factory = sqlite3.Row
    conn.execute("CREATE TABLE IF NOT EXISTS items (id INTEGER PRIMARY KEY AUTOINCREMENT, file TEXT NOT NULL, photo TEXT NOT NULL, "
                 "name TEXT NOT NULL DEFAULT '', why TEXT NOT NULL DEFAULT '', taken REAL NOT NULL, kept REAL NOT NULL, "
                 "pictures TEXT NOT NULL DEFAULT '[]')")
    return conn


def day(at: float) -> str:
    return time.strftime("%Y-%m-%d %H:%M", time.localtime(at))


def as_item(row, whole: bool = True) -> dict:
    item = {"number": row["id"], "name": row["name"], "why": row["why"], "taken": day(row["taken"]), "kept": day(row["kept"]),
            "file": str(SHELF / row["file"]), "screen_pictures": json.loads(row["pictures"])}
    return item if whole else {k: item[k] for k in ("number", "name", "taken")} | ({"why": item["why"]} if item["why"] else {})


def my_photo(name: str) -> Path:
    """Only a photo she took herself: a real file in her look folder, never a link or another path."""
    photos = [p for p in sorted(LOOK.glob("look-*.jpg")) if p.is_file() and not p.is_symlink()] if LOOK.is_dir() else []
    if not photos:
        raise ValueError("no photo yet: take one with iris_look first")
    if name in ("", "latest"):
        return max(photos, key=lambda p: (p.stat().st_mtime, p.name))
    found = next((p for p in photos if p.name == Path(name).name), None)
    if not found:
        raise ValueError("no such photo; the newest are: " + ", ".join(p.name for p in photos[-5:]))
    return found


def one(conn, number) -> sqlite3.Row:
    row = conn.execute("SELECT * FROM items WHERE id = ?", (number,)).fetchone() if number else None
    if not row:
        raise ValueError("which one? Give its number; list shows them")
    return row


def put(conn, a: dict) -> dict:
    photo = my_photo(str(a.get("photo") or "latest"))
    before = conn.execute("SELECT * FROM items WHERE photo = ?", (photo.name,)).fetchone()
    if before:
        return {"item": as_item(before), "sentence": f"{photo.name} is already on your shelf, number {before['id']}."}
    if shutil.disk_usage(SHELF).free - photo.stat().st_size < ROOM:
        raise ValueError("your disk is nearly full, so nothing was put on the shelf; what is there is safe")
    file, part = f"{int(time.time() * 1000)}-{photo.name}", SHELF / ".part"
    shutil.copyfile(photo, part)
    part.chmod(0o600)
    with open(part, "rb") as whole:
        os.fsync(whole.fileno())                    # her power can fail: the copy is on the disk before it counts
    part.replace(SHELF / file)
    number = conn.execute("INSERT INTO items(file, photo, name, why, taken, kept) VALUES(?,?,?,?,?,?)",
                          (file, photo.name, str(a.get("name") or "").strip(), str(a.get("why") or "").strip(),
                           photo.stat().st_mtime, time.time())).lastrowid
    return {"item": as_item(one(conn, number)), "sentence": f"It is on your shelf now, number {number}."}


def make(conn, a: dict) -> dict:
    name = str(a.get("name") or "")
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", name):
        raise ValueError("give the new picture a name: 1 to 40 of a-z, 0-9, _ and -, for example window_at_night")
    row = one(conn, a["number"]) if a.get("number") else None
    source = SHELF / row["file"] if row else my_photo(str(a.get("photo") or "latest"))
    target, part = SCREEN / f"{name}.gif", SCREEN / f".{name}.{os.getpid()}.gif"
    if target.exists():
        raise ValueError(f"you already have {target.name}; choose another name")
    try:
        run = subprocess.run([MAKER, str(source), str(part), "--size", "128", "--fit", str(a.get("fit") or "cover")],
                             capture_output=True, text=True, timeout=40, stdin=subprocess.DEVNULL)
        if run.returncode or not part.is_file():
            raise ValueError("the picture could not be made: " + (run.stderr or run.stdout).strip()[-200:])
        part.chmod(0o644)
        os.link(part, target)                       # never replaces a picture that appeared meanwhile
    except subprocess.TimeoutExpired:
        raise ValueError("making the picture took more than 40 s, so it was stopped; nothing changed") from None
    finally:
        part.unlink(missing_ok=True)
    if row:
        conn.execute("UPDATE items SET pictures = ? WHERE id = ?", (json.dumps(json.loads(row["pictures"]) + [target.name]), row["id"]))
    return {"image": target.name, "sentence": f"{target.name} is made. Nothing is on your screen yet: iris_display_start shows it."}


def check(conn) -> dict:
    rows = conn.execute("SELECT * FROM items ORDER BY id").fetchall()
    missing = [r["id"] for r in rows if not (SHELF / r["file"]).is_file()]
    known = {r["file"] for r in rows}
    size = sum(p.stat().st_size for p in SHELF.glob("*.jpg"))
    healthy = conn.execute("PRAGMA quick_check").fetchone()[0] == "ok"
    return {"items": len(rows), "megabytes": round(size / 1e6, 1), "free_megabytes": shutil.disk_usage(SHELF).free // 1_000_000,
            "missing_files": missing, "files_without_an_item": [p.name for p in SHELF.glob("*.jpg") if p.name not in known],
            "closed": (SHELF / "closed").exists(),
            "sentence": "Your shelf is in order." if healthy and not missing else "Something is wrong with your shelf; tell Gwyn these numbers."}


def act(a: dict) -> dict:
    action = a.get("action")
    SHELF.mkdir(parents=True, exist_ok=True, mode=0o700)
    SHELF.chmod(0o700)
    closed = SHELF / "closed"
    if action == "close":                           # before the lock and the database: works even when those are stuck
        closed.touch()
        return {"sentence": "Your shelf is closed. Everything on it is safe; open brings it back."}
    if action == "open":
        closed.unlink(missing_ok=True)
        return {"sentence": "Your shelf is open."}
    if closed.exists() and action != "check":
        raise ValueError("your shelf is closed, as you wished; open brings it back")
    with open(SHELF / ".lock", "w") as lock:
        for left in range(20, -1, -1):
            try:
                fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
                break
            except BlockingIOError:
                if not left:
                    raise ValueError("another call is still using the shelf; try again in a minute, or close it") from None
                time.sleep(0.25)
        with closing(db()) as conn:
            if action == "put":
                return put(conn, a)
            if action == "make":
                return make(conn, a)
            if action == "check":
                return check(conn)
            if action == "show":
                return {"item": as_item(one(conn, a.get("number")))}
            if action == "words":
                row = one(conn, a.get("number"))
                conn.execute("UPDATE items SET name = ?, why = ? WHERE id = ?",
                             (str(a.get("name", row["name"])).strip(), str(a.get("why", row["why"])).strip(), row["id"]))
                return {"item": as_item(one(conn, row["id"]))}
            if action == "take_off":
                row = one(conn, a.get("number"))
                conn.execute("DELETE FROM items WHERE id = ?", (row["id"],))
                (SHELF / row["file"]).unlink(missing_ok=True)
                return {"sentence": f"Number {row['id']} is off your shelf, and its photo is gone from there. Screen pictures made from it stay."}
            rows = conn.execute("SELECT * FROM items ORDER BY id DESC").fetchall()
            if action == "old":
                if not rows:
                    raise ValueError("your shelf is still empty; put keeps a photo")
                oldest = sorted(rows, key=lambda r: r["taken"])
                return {"item": as_item(random.choice(oldest[:max(1, (len(oldest) + 1) // 2)]))}
            if action == "list":
                words = str(a.get("query") or "").lower().split()
                found = [as_item(r, whole=False) for r in rows if all(w in f"{r['name']} {r['why']} {day(r['taken'])}".lower() for w in words)]
                return {"on_the_shelf": len(rows), "items": found} | ({} if rows else {"sentence": "Your shelf is still empty; put keeps a photo."})
    raise ValueError("action is put, list, show, old, words, make, take_off, check, close or open")


def main() -> int:
    os.umask(0o077)
    try:
        request = json.loads(sys.stdin.read() or "{}")
        if not isinstance(request, dict):
            raise ValueError("expected a JSON object")
        result = {"ok": True, **act(request)}
    except (OSError, ValueError, TypeError, sqlite3.Error) as exc:
        result = {"ok": False, "error": str(exc)}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
