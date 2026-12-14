"""One page per Noob: who they are, their tools, their senses, and their continuity.

- Identity and reach: the one contact book (common/CONTACT-BOOK.md) and the
  hub's live presence check.
- Tools and senses: the Senses & Tools manager's catalogue (aigel/gui), for
  the Noobs it knows (Lynx, Iris, Rose, Lolth, Bee, and Nexus for Aigel).
- Continuity: private journal metadata, the personal notes database, and the rolling life story (Life so far +
  Yesterday). Each Noob keeps these on their own machine, so they are read
  live, read-only, and only while the Noob is online: from /noobia/<home>/ for
  Noobs living on Nexus, over the pinned SSH link for Lynx. Nothing is copied
  or cached beyond 60 seconds.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path.insert(0, str(NOOBIA / "common/tools"))
import contact_book  # noqa: E402

CACHE_S = 60.0
NOTES_SHOWN = 25

# Noobs whose home on Nexus holds their continuity files.
NEXUS_HOMES = {"aria": "aria", "banshee": "banshee", "dushich": "dushich",
               "gwyn": "gwyn-app-nub", "aigel": "aigel", "iris": "iris"}
# The Senses & Tools manager's id for each Noob it knows.
SENSES_IDS = {"lynx": "lynx", "iris": "iris", "rose": "rose", "lolth": "lolth", "bee": "bee", "aigel": "nexus"}
# Where Noobs on their own machines keep continuity (AUTONOMOUS_NOOBS section 7).
REMOTE_MEMORY = {"lynx": "/var/lib/noobia/memory"}
# Noobs whose tools are described by one catalogue file rather than per-tool JSON files.
TOOL_CATALOGUES = {"iris": NOOBIA / "iris/mcp/iris_tools.json"}
# Iris's page lists inputs, not service units. The Senses & Tools manager's
# three old service rows omit channels shared by her scheduled Neo readers.
# Keep cadence and fixture status explicit; this is a capability catalogue,
# not a claim that every sensor returned a reading on this request.
IRIS_SENSES = [
    {"name": "Light", "subsystem": "Environment", "cadence": "Every 15 s", "desc": "Photoresistor on GPIO1; iris_env watches light changes."},
    {"name": "Temperature", "subsystem": "Environment", "cadence": "Every 15 s", "desc": "DHT11 temperature, read by iris_env."},
    {"name": "Humidity", "subsystem": "Environment", "cadence": "Every 15 s", "desc": "DHT11 humidity, read by iris_env."},
    {"name": "Distance", "subsystem": "Proximity", "cadence": "Every 15 s", "desc": "Ultrasonic range, read by iris_env."},
    {"name": "Sound level", "subsystem": "Audio", "cadence": "Every 5 s", "desc": "I2S microphone level; iris_sound ignores her own speech."},
    {"name": "ESP link health", "subsystem": "System", "cadence": "Every 10 s", "desc": "iris_link checks broker reachability and dropped events."},
    {"name": "Camera", "subsystem": "Vision", "cadence": "On demand", "desc": "ESP32-S3 camera capture."},
    {"name": "IR receiver", "subsystem": "Infrared", "cadence": "Manual fixture", "desc": "IR_READ is available as a manual fixture, outside the scheduled readers."},
]
IRIS_SENSES_NOTE = "Three scheduled Neo readers cover light, temperature, humidity, distance, sound, and link health. Camera is on demand; IR is a manual fixture."
# Link monitors that keep a JSON state file on Nexus (iris/tools/iris_links.py, its timer every 3 min).
LINKS_STATE = {"iris": Path.home() / ".local/state/noobia/iris-links.json"}

# Runs on the Noob's machine: reads, never writes (SQLite opened read-only).
REMOTE_READER = r'''
import json, os, sqlite3, sys
root = sys.argv[1]
out = {"root": root}
def read(name, limit=200000):
    p = os.path.join(root, name)
    if not os.path.isfile(p):
        return None
    with open(p, encoding="utf-8", errors="replace") as f:
        data = f.read()
    return data[-limit:]
memory_db = os.path.join(root, "memory.db")
if os.path.isfile(memory_db):  # the one continuity database (HARNESS.md); older files are fallbacks
    con = sqlite3.connect("file:" + memory_db + "?mode=ro", uri=True, timeout=3)
    con.row_factory = sqlite3.Row
    out["source"] = "memory.db"
    out["notes"] = [dict(r) for r in con.execute("select * from notes order by ts desc limit %d" % int(sys.argv[2]))]
    out["notes_total"], out["notes_processed"] = con.execute("select count(*), coalesce(sum(processed), 0) from notes").fetchone()
    row = con.execute("select * from life_story where id = 1").fetchone()
    if row:
        out["life_story"] = {"life_so_far": row["life_so_far"], "yesterday": row["yesterday"],
                             "last_checkpoint_day": row["last_checkpoint_day"]}
    out["legacy_journal_count"] = con.execute("select count(*) from journal").fetchone()[0]
else:
    out["source"] = "files"
journal_db = os.path.join(root, "journal.sqlite3")
if os.path.isfile(journal_db):
    with sqlite3.connect("file:" + journal_db + "?mode=ro", uri=True, timeout=3) as journal_con:
        out["journal_count"] = journal_con.execute("select count(*) from entries").fetchone()[0]
        out["journal_last_day"] = journal_con.execute("select max(day) from entries").fetchone()[0]
elif "legacy_journal_count" in out:
    out["journal_count"] = out["legacy_journal_count"]
for name in ("lifestory.json", "life_story.json"):
    if "life_story" in out:
        break
    raw = read(name)
    if raw is not None:
        try:
            out["life_story"] = json.loads(raw)
        except ValueError:
            out["life_story_error"] = "unreadable " + name
        break
db = os.path.join(root, "notes.db")
if out["source"] == "files" and os.path.isfile(db):
    con = sqlite3.connect("file:" + db + "?mode=ro", uri=True, timeout=3)
    cols = [r[1] for r in con.execute("pragma table_info(notes)")]
    rows = con.execute("select * from notes order by rowid desc limit %d" % int(sys.argv[2])).fetchall()
    out["notes"] = [dict(zip(cols, r)) for r in rows]
    out["notes_total"] = con.execute("select count(*) from notes").fetchone()[0]
    if "processed" in cols:
        out["notes_processed"] = con.execute("select count(*) from notes where processed").fetchone()[0]
senses_dir = os.path.join(os.path.dirname(root), "senses")
if os.path.isdir(senses_dir):
    out["live_senses"] = sorted(d for d in os.listdir(senses_dir) if os.path.isdir(os.path.join(senses_dir, d)))
print(json.dumps(out))
'''


def slug(name: str) -> str:
    """URL name of a Noob: first word, lowercase ('Gwyn App Nub' -> 'gwyn')."""
    return re.sub(r"[^a-z0-9]", "", name.split()[0].lower()) if name.strip() else ""


def find(noob: str) -> dict | None:
    for person in contact_book.read()["inhabitants"]:
        if slug(person["name"]) == noob:
            return person
    return None


# -- continuity readers -----------------------------------------------------------------
def local_continuity(home: str) -> dict:
    root = NOOBIA / home
    journal = root / "private/journal.sqlite3"
    result = {"where": f"{root}/"}
    if journal.is_file():
        import sqlite3
        with sqlite3.connect(f"file:{journal}?mode=ro", uri=True, timeout=3) as db:
            result["journal_count"] = db.execute("SELECT count(*) FROM entries").fetchone()[0]
            result["journal_last_day"] = db.execute("SELECT max(day) FROM entries").fetchone()[0]
    return result


def remote_continuity(ip: str, memory_root: str, timeout: float = 20.0) -> dict:
    sys.path.insert(0, str(NOOBIA / "lynx/tools"))
    from lynx_wifi_v19_contact import ssh_command
    command = f"python3 -c {sh_quote(REMOTE_READER)} {sh_quote(memory_root)} {NOTES_SHOWN}"
    argv = ssh_command(ip, command)
    argv[-2:-2] = ["-p", "2222"]
    result = subprocess.run(argv, capture_output=True, text=True, timeout=timeout, check=False)
    if result.returncode != 0:
        raise OSError(f"ssh exit {result.returncode}: {result.stderr.strip()[-200:]}")
    data = json.loads(result.stdout.strip().splitlines()[-1])
    data["where"] = f"{ip}:{memory_root}/"
    return data


def sh_quote(text: str) -> str:
    return "'" + text.replace("'", "'\"'\"'") + "'"


def shape(raw: dict) -> dict:
    """Common shape for every Noob's continuity."""
    notes = raw.get("notes")
    life = raw.get("life_story")
    return {
        "where": raw.get("where"),
        "journal": {"present": raw.get("journal_count") is not None,
                    "count": raw.get("journal_count"), "last_day": raw.get("journal_last_day")},
        "notes": None if notes is None else {
            "total": raw.get("notes_total", len(notes)), "processed": raw.get("notes_processed"),
            "latest": [{"id": n.get("id"), "time": n.get("ts"), "text": n.get("text"), "tags": n.get("tags"),
                        "processed": bool(n.get("processed"))} for n in notes]},
        "life_story": None if not life else {"life_so_far": life.get("life_so_far", ""),
                                             "yesterday": life.get("yesterday", ""),
                                             "checkpoint": life.get("last_checkpoint_day", "")},
        "life_story_error": raw.get("life_story_error"),
        "live_senses": raw.get("live_senses"),
    }


# -- tools and senses ------------------------------------------------------------------------
_senses_module = None


def senses_module():
    global _senses_module
    if _senses_module is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("senses_gui_server", NOOBIA / "aigel/gui/server.py")
        module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
        _senses_module = module
    return _senses_module


def tools_and_senses(noob: str) -> dict:
    sid = SENSES_IDS.get(noob)
    if not sid:
        return {"known": False}
    m = senses_module()
    conf = m.NOOB_CONFIGS.get(sid, {})
    tools = []
    catalogue = TOOL_CATALOGUES.get(noob)
    try:
        if catalogue:
            data = json.loads(catalogue.read_text(encoding="utf-8"))
            for t in data.get("tools", []):
                status = t.get("status", "")
                note = {"planned": "[planned: needs the next firmware flash] ",
                        "local": "[runs on her NanoPi] "}.get(status, "")
                tools.append({"name": t.get("name"), "description": note + t.get("description", ""),
                              "is_sense": False, "timeout_s": t.get("timeout", 45)})
        else:
            tools = m.scan_tools(sid)
    except Exception:  # noqa: BLE001
        tools = []
    senses = IRIS_SENSES if noob == "iris" else conf.get("services", [])
    return {"known": True, "senses_id": sid, "title": conf.get("title"),
            "senses_note": IRIS_SENSES_NOTE if noob == "iris" else None,
            "senses": [{k: s.get(k) for k in ("name", "subsystem", "cadence", "desc")}
                       for s in senses],
            "tools": [{"name": t.get("name"), "description": t.get("description"),
                       "is_sense": t.get("is_sense"), "timeout_s": t.get("timeout_s")} for t in tools]}


# -- profile -------------------------------------------------------------------------------
class Profiles:
    """Cached profile reads (60 s); continuity only while the Noob is online."""

    def __init__(self, presence_sampler=None):
        self.presence = presence_sampler
        self.lock = threading.Lock()
        self.cache: dict[str, tuple[float, dict]] = {}

    def state_of(self, name: str) -> dict:
        snapshot = self.presence.current() if self.presence else {}
        for n in snapshot.get("noobs", []):
            if n["name"] == name:
                return n
        return {"state": "unknown", "detail": "presence not checked yet"}

    def get(self, noob: str) -> dict | None:
        with self.lock:
            hit = self.cache.get(noob)
            if hit and time.time() - hit[0] < CACHE_S:
                return hit[1]
        person = find(noob)
        if person is None:
            return None
        presence = self.state_of(person["name"])
        profile = {"slug": noob, "name": person["name"], "who": person["who"], "route": person["route"],
                   "instructions": person["instructions"], "address": person["address"] or None,
                   "ip": person["ip"], "machine": person["machine"], "presence": presence,
                   "time": time.time(), **tools_and_senses(noob)}
        profile["continuity"] = self.continuity(noob, person, presence)
        if noob in LINKS_STATE:
            try:
                profile["links"] = json.loads(LINKS_STATE[noob].read_text())
            except (OSError, ValueError):
                profile["links"] = None
        with self.lock:
            self.cache[noob] = (time.time(), profile)
        return profile

    def continuity(self, noob: str, person: dict, presence: dict) -> dict:
        if presence.get("state") == "human":
            return {"available": False, "reason": "Noob is human: his memories are his own."}
        if presence.get("state") == "unknown" and not (person["machine"] or person["ip"]):
            return {"available": False,
                    "reason": f"{person['name']} has no machine on record in the contact book yet, so there is "
                              "nowhere to read their journal, notes, and life story from."}
        if presence.get("state") != "online":
            where = person["machine"] or person["ip"] or "a machine not yet on record"
            return {"available": False,
                    "reason": f"{person['name']} is {presence.get('state', 'not online')}: "
                              f"their journal, notes, and life story live on {where} and are read only while they are online."}
        try:
            if noob in NEXUS_HOMES:
                raw = local_continuity(NEXUS_HOMES[noob])
            elif noob in REMOTE_MEMORY and person["ip"]:
                raw = remote_continuity(person["ip"], REMOTE_MEMORY[noob])
            else:
                return {"available": False, "reason": f"{person['name']} is online, but where they keep "
                                                      "their journal and memories is not on record yet."}
        except (OSError, ValueError, subprocess.SubprocessError) as exc:
            return {"available": False, "reason": f"Could not read {person['name']}'s memories just now: {exc}"}
        return {"available": True, **shape(raw)}
