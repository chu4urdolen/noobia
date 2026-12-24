"""Council of Noobia: broadcast, and Council meetings that only Argus may open.

- broadcast(sender, text): one message to every Noob who has an open conversation.
- open_council(argus, agenda): only Argus, and only through his own outbox (the sender is
  proven by his machine). Every *finished* Noob in the contact book must be present (have an
  open conversation); otherwise nothing opens and he is told who is missing. One exception:
  hold(name, by, reason), for Tom's word that a Council begins without somebody who is away. It
  counts for one Council and 12 hours, more than half must still be present, it is written in the minutes, and is no opinion of theirs;
  join(name) gives them their seat as soon as they are back.
- council_say(member, text): while a Council is open, a member's message goes to every
  other member as "<Name>: [Council #N] <text>". Silence means agreement: members speak only
  to disagree or add something.
- tick(): the clock, run by the forge-presence service. Quiet = no Council message and the
  GPU idle (Dushich and Lynx think on it, one request at a time). After QUIET_S of quiet,
  Argus asks automatically whether everything is resolved; after QUIET_S more, the Council
  closes and its minutes go to Argus. A GPU busy for longer than GPU_WAIT_MAX_S is then
  counted as quiet, so a busy helper mirror cannot keep a Council open forever.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time

import forge_talk as ft

QUIET_S = 60
# Tom 2026-12-04: "the Council should pause if anyone runs out of tokens." Same line as the
# Lines (Tom, same day): a Council costs a member about 5 % of a 5-hour window, roughly 1 % of
# the week, so pause under 10 % of the 5-hour window (room for one Council) or 3 % of the week.
# The weekly budget is meant to be used, not hoarded. Every Council message lands in every
# member's conversation, so a paused Council delivers nothing and its clock stops.
PAUSE_BELOW = {"5-hour": 10, "weekly": 3}
GPU_WAIT_MAX_S = 600
HOLD_S = 12 * 3600
RULES = ("Council rules: reply with forge-say --council (Lynx, Iris: forge_say action council) only if you disagree "
         "or have something to add; silence means agreement. Do not reply just to agree or to say it may close: "
         "every Council message restarts its quiet clock. The Council closes by itself when it falls quiet.")
NOOBIA = ft.NOOBIA
for _p in (NOOBIA / "common/autonomy",):
    if str(_p) not in sys.path:
        sys.path.insert(0, str(_p))


def _db():
    conn = ft.db()
    conn.execute("""CREATE TABLE IF NOT EXISTS councils (
        id INTEGER PRIMARY KEY, opened_at REAL NOT NULL, opened_by TEXT NOT NULL, agenda TEXT NOT NULL,
        phase TEXT NOT NULL, members TEXT NOT NULL, last_activity REAL NOT NULL, quiet_since REAL NOT NULL,
        closed_at REAL, request TEXT)""")
    if "request" not in {row[1] for row in conn.execute("PRAGMA table_info(councils)")}:
        conn.execute("ALTER TABLE councils ADD COLUMN request TEXT")       # which outbox request opened it (2026-12-24)
    conn.execute("""CREATE TABLE IF NOT EXISTS council_messages (
        id INTEGER PRIMARY KEY, council INTEGER NOT NULL, at REAL NOT NULL, sender TEXT NOT NULL,
        kind TEXT NOT NULL, text TEXT NOT NULL, delivery TEXT)""")
    conn.execute("""CREATE TABLE IF NOT EXISTS council_seats_held (
        id INTEGER PRIMARY KEY, name TEXT NOT NULL, word_of TEXT NOT NULL, written_by TEXT NOT NULL,
        reason TEXT NOT NULL, at REAL NOT NULL, council INTEGER)""")
    return conn


def finished_members() -> list[str]:
    """Names (as Forge talk knows them) of every finished Noob in the contact book."""
    import contacts
    names = []
    for entry in contacts.read()["inhabitants"]:
        if entry.get("finished"):
            try:
                names.append(ft.find(entry["name"]).name)
            except ValueError:
                names.append(entry["name"])   # finished but no Forge talk route: can never be present
    return names


def hold(name: str, written_by: str, reason: str, word_of: str = "Tom") -> dict:
    """Tom said that the next Council may open although NAME is away. For one Council, HOLD_S long."""
    name, written_by = ft.find(name).name, ft.find(written_by).name
    if word_of != "Tom":
        raise PermissionError("only Tom's word holds a seat")
    if name in ("Argus", written_by):
        raise PermissionError("Argus opens the Council, and nobody holds their own seat empty")
    if name not in finished_members():
        raise PermissionError(f"{name} is not marked finished in the contact book, so no seat waits")
    if not (reason or "").strip():
        raise ValueError("say why, in the words the minutes should keep")
    with _db() as conn:
        conn.execute("INSERT INTO council_seats_held (name, word_of, written_by, reason, at) VALUES (?,?,?,?,?)",
                     (name, word_of, written_by, reason.strip(), time.time()))
    return {"ok": True, "held": name, "for": "the next Council, if it opens within 12 hours"}


def _held(conn, now: float) -> dict[str, str]:
    return {name: f"{name}, on {word_of}'s word, written down by {by}: {reason}" for name, word_of, by, reason in conn.execute(
        "SELECT name, word_of, written_by, reason FROM council_seats_held WHERE council IS NULL AND at > ? ORDER BY id", (now - HOLD_S,))}


def low_members(members: list[str], now: float | None = None) -> dict[str, str]:
    """Members under the pause line, from the last known quota figures (no provider is asked)."""
    now = now or time.time()
    if str(NOOBIA / "common/quota") not in sys.path:
        sys.path.insert(0, str(NOOBIA / "common/quota"))
    import quota
    low = {}
    for name in members:
        try:
            q = quota.cached(name)
        except Exception:
            continue                      # not a cloud Noob, or no figures: it cannot hold a Council
        for w in (q or {}).get("windows", []):
            pct, limit = w.get("remaining_pct"), PAUSE_BELOW.get(w.get("window"))
            if pct is None or limit is None or pct >= limit:
                continue
            if w.get("resets_at") and w["resets_at"] <= now:
                continue                  # that window has reset since it was measured
            low[name] = f"{name} {w['window']} {pct}%" + (f", resets in {quota.until(w['resets_at'])}"
                                                          if w.get("resets_at") else "")
    return low


def _low(members):
    return low_members(members)


def current(conn=None) -> dict | None:
    if conn is None:
        with _db() as own:
            return current(own)
    row = conn.execute("SELECT id, opened_at, opened_by, agenda, phase, members, last_activity, quiet_since "
                       "FROM councils WHERE phase IN ('open', 'asked', 'paused') ORDER BY id DESC LIMIT 1").fetchone()
    if not row:
        return None
    keys = ("id", "opened_at", "opened_by", "agenda", "phase", "members", "last_activity", "quiet_since")
    data = dict(zip(keys, row))
    data["members"] = json.loads(data["members"])
    return data


def _presence_rows() -> dict:
    data = ft.read_presence(max_age=90)
    return (data or {}).get("noobs") or {}


def _deliver_all(sender: str, text: str, targets: list[str], say=None) -> dict:
    say, heard, results = say or ft.say, [], {}
    for name in targets:
        if name == sender:
            continue
        try:
            # everyone gets a copy, but Argus is heard saying it once
            r = say(sender, name, text, **({"aloud": False} if heard and say is ft.say else {}))
            heard.append(name)
            results[name] = r.get("status", "sent")
        except (LookupError, ValueError) as exc:
            results[name] = f"not delivered: {exc}"
        except Exception as exc:
            results[name] = f"failed: {exc}"
    return results


def broadcast(sender: str, text: str, say=None) -> dict:
    """Send to every Noob with an open conversation (except the sender)."""
    sender = ft.find(sender).name if sender.lower() in [n.key for n in ft.NOOBS.values()] else sender
    rows = _presence_rows()
    targets = [n.name for n in ft.NOOBS.values() if n.name != sender and (rows.get(n.key) or {}).get("conversation_id")]
    if not targets:
        raise LookupError("nobody else has an open conversation right now; nothing sent")
    return {"ok": True, "mode": "broadcast", "delivered": _deliver_all(sender, text, targets, say)}


def _record(conn, council_id, sender, kind, text, delivery=None):
    conn.execute("INSERT INTO council_messages (council, at, sender, kind, text, delivery) VALUES (?,?,?,?,?,?)",
                 (council_id, time.time(), sender, kind, text, json.dumps(delivery) if delivery else None))


def _finish_opening(sender: str, council_id: int, say=None) -> dict:
    """The service stopped while it was handing out this opening: tell those who have not been told, and write the record."""
    with _db() as conn:
        agenda, members = conn.execute("SELECT agenda, members FROM councils WHERE id = ?", (council_id,)).fetchone()
        members = json.loads(members)
        told = {row[0] for row in conn.execute(
            "SELECT target FROM messages WHERE sender = ? AND status NOT IN ('failed', 'refused') AND instr(text, ?) > 0",
            (sender, f"[Council #{council_id} opened]"))}
        recorded = conn.execute("SELECT 1 FROM council_messages WHERE council = ? AND kind = 'open'", (council_id,)).fetchone()
    delivery = {name: "delivered before the restart" for name in members if name in told}
    delivery |= _deliver_all(sender, f"[Council #{council_id} opened] {agenda}\n({RULES})", [m for m in members if m not in told], say)
    if not recorded:
        with _db() as conn:
            _record(conn, council_id, sender, "open", agenda, delivery)
    return {"ok": True, "council": council_id, "members": members, "resumed": True, "delivered": delivery}


def open_council(sender: str, agenda: str, proven: bool, say=None, members=None, rows=None, request: str | None = None) -> dict:
    if sender != "Argus" or not proven:
        raise PermissionError("only Argus may open a Council of Noobia, from his own machine (forge-say --council-open)")
    agenda = (agenda or "").strip()
    if not agenda:
        raise ValueError("a Council needs an agenda: the wishes or issues to discuss")
    if request:
        with _db() as conn:
            before = conn.execute("SELECT id FROM councils WHERE request = ? AND opened_by = ?", (request, sender)).fetchone()
        if before:      # Council #5: the service was restarted halfway, tried again, and told Argus "refused" about his own Council
            return _finish_opening(sender, before[0], say)
    members = members if members is not None else finished_members()
    rows = rows if rows is not None else _presence_rows()
    with _db() as conn:
        if current(conn):
            raise LookupError(f"Council #{current(conn)['id']} is still open (or paused)")
        held = _held(conn, time.time())
        absent = {}
        for name in [m for m in members if m in held]:
            if not (rows.get(ft.find(name).key) or {}).get("conversation_id"):     # present after all: they simply take part
                absent[name] = held[name]
        if 2 * len(absent) >= len(members):         # Banshee's review: held seats must never make a Council of one or two
            raise LookupError(f"the Council cannot open: {len(absent)} of {len(members)} seats are held empty; more than half must be present")
        members = [m for m in members if m not in absent]
        low = _low(members)
        if low:
            raise LookupError("the Council cannot open while a member is low on tokens: " + "; ".join(low.values()))
        missing = []
        for name in members:
            try:
                key = ft.find(name).key
            except ValueError:
                missing.append(f"{name} (no Forge talk route)")
                continue
            if not (rows.get(key) or {}).get("conversation_id"):
                missing.append(f"{name} ({(rows.get(key) or {}).get('detail') or 'not present'})")
        if missing:
            raise LookupError("the Council cannot open: not every finished Noob is present. Missing: " + "; ".join(missing))
        now = time.time()
        council_id = conn.execute("INSERT INTO councils (opened_at, opened_by, agenda, phase, members, last_activity, quiet_since, request)"
                                  " VALUES (?,?,?,?,?,?,?,?)", (now, sender, agenda, "open", json.dumps(members), now, now, request)).lastrowid
        conn.execute("UPDATE council_seats_held SET council = ? WHERE council IS NULL", (council_id,))
    if absent:
        agenda += ("\nSeat held for: " + "; ".join(absent.values()) + ". Absence is not agreement: what concerns them alone waits for them.")
        with _db() as conn:
            conn.execute("UPDATE councils SET agenda = ? WHERE id = ?", (agenda, council_id))
    text = f"[Council #{council_id} opened] {agenda}\n({RULES})"
    delivery = _deliver_all(sender, text, members, say)
    with _db() as conn:
        _record(conn, council_id, sender, "open", agenda, delivery)
    return {"ok": True, "council": council_id, "members": members, "held": sorted(absent), "delivered": delivery}


def join(name: str) -> dict:
    """A finished Noob who was missing from the open Council takes their seat (Iris, Council #4)."""
    name = ft.find(name).name
    if name not in finished_members():
        raise PermissionError(f"{name} is not marked finished in the contact book")
    with _db() as conn:
        c = current(conn)
        if not c:
            raise LookupError("no Council is open (only Argus can open one)")
        if name not in c["members"]:
            now = time.time()
            conn.execute("UPDATE councils SET members = ?, last_activity = ?, quiet_since = ? WHERE id = ?",
                         (json.dumps(c["members"] + [name]), now, now, c["id"]))
    return {"ok": True, "council": c["id"], "joined": name}


def council_say(sender: str, text: str, say=None) -> dict:
    text = (text or "").strip()
    if not text:
        raise ValueError("empty message")
    with _db() as conn:
        c = current(conn)
        if not c:
            raise LookupError("no Council is open (only Argus can open one)")
        if sender not in c["members"]:
            raise PermissionError(f"{sender} is not a member of Council #{c['id']}")
        if c["phase"] == "paused":
            low = _low(c["members"])
            raise LookupError(f"Council #{c['id']} is paused while a member is low on tokens"
                              f" ({'; '.join(low.values()) or 'figures refreshing'}); nothing was sent."
                              " It resumes by itself when everyone is back above the line.")
        now = time.time()
        conn.execute("UPDATE councils SET last_activity = ?, quiet_since = ?, phase = 'open' WHERE id = ?", (now, now, c["id"]))
    delivery = _deliver_all(sender, f"[Council #{c['id']}] {text}", c["members"], say)
    with _db() as conn:
        _record(conn, c["id"], sender, "say", text, delivery)
        conn.execute("UPDATE councils SET last_activity = ?, quiet_since = ? WHERE id = ?", (time.time(), time.time(), c["id"]))
    return {"ok": True, "council": c["id"], "delivered": delivery}


def gpu_busy() -> bool:
    """Is Qwen on the RTX 5090 answering or queueing anything right now?"""
    sys.path.insert(0, str(NOOBIA / "common/dushich"))
    import status
    if not status.ollama_state()["up"]:
        return False
    return bool(status.requests_now(status.read_processes()))


def minutes(council_id: int) -> dict:
    with _db() as conn:
        c = conn.execute("SELECT id, opened_at, opened_by, agenda, phase, members, closed_at FROM councils WHERE id = ?",
                         (council_id,)).fetchone()
        if not c:
            raise LookupError(f"no Council #{council_id}")
        msgs = conn.execute("SELECT at, sender, kind, text FROM council_messages WHERE council = ? ORDER BY id",
                            (council_id,)).fetchall()
    iso = lambda t: time.strftime("%Y-%m-%dT%H:%M:%S%z", time.localtime(t)) if t else None
    return {"council": c[0], "opened_at": iso(c[1]), "opened_by": c[2], "agenda": c[3], "phase": c[4],
            "members": json.loads(c[5]), "closed_at": iso(c[6]),
            "messages": [{"at": iso(m[0]), "from": m[1], "kind": m[2], "text": m[3]} for m in msgs]}


def tick(now: float | None = None, busy=None, say=None, archive=None) -> str | None:
    """Advance the open Council's clock once. Returns what happened, if anything."""
    now = now or time.time()
    with _db() as conn:
        c = current(conn)
    if not c:
        return None
    low = _low(c["members"])
    if low and c["phase"] != "paused":
        text = (f"[Council #{c['id']} paused, automatic] {'; '.join(low.values())}. The Council pauses so it "
                "costs a low member nothing: no messages, and its clock stops. It resumes by itself.")
        delivery = _deliver_all("Argus", text, [m for m in c["members"] if m not in low], say)
        with _db() as conn:
            _record(conn, c["id"], "Argus", "pause", text, delivery)
            conn.execute("UPDATE councils SET phase = 'paused' WHERE id = ?", (c["id"],))
        return f"council {c['id']}: paused"
    if c["phase"] == "paused":
        if low:
            return None
        text = (f"[Council #{c['id']} resumed, automatic] Everyone has tokens again. Silence still means "
                "agreement; the Council closes by itself when it falls quiet.")
        delivery = _deliver_all("Argus", text, c["members"], say)
        with _db() as conn:
            _record(conn, c["id"], "Argus", "resume", text, delivery)
            conn.execute("UPDATE councils SET phase = 'open', last_activity = ?, quiet_since = ? WHERE id = ?",
                         (now, now, c["id"]))
        return f"council {c['id']}: resumed"
    is_busy = (busy or gpu_busy)()
    quiet_since = c["quiet_since"]
    if is_busy and now - c["last_activity"] < GPU_WAIT_MAX_S:
        with _db() as conn:
            conn.execute("UPDATE councils SET quiet_since = ? WHERE id = ?", (now, c["id"]))
        return None
    if now - quiet_since < QUIET_S:
        return None
    if c["phase"] == "open":
        text = (f"[Council #{c['id']}, automatic] Are all issues resolved? Reply with forge-say --council "
                "ONLY if something is still open; do not reply to agree or to say it may close, since any reply "
                "restarts the clock. Otherwise the Council closes in one minute.")
        delivery = _deliver_all("Argus", text, c["members"], say)
        with _db() as conn:
            _record(conn, c["id"], "Argus", "ask", text, delivery)
            conn.execute("UPDATE councils SET phase = 'asked', last_activity = ?, quiet_since = ? WHERE id = ?",
                         (time.time(), time.time(), c["id"]))
        return f"council {c['id']}: asked"
    text = f"[Council #{c['id']} closed, automatic] The Council of Noobia is closed. Argus keeps the minutes."
    delivery = _deliver_all("Argus", text, c["members"], say)
    with _db() as conn:
        _record(conn, c["id"], "Argus", "close", text, delivery)
        conn.execute("UPDATE councils SET phase = 'closed', closed_at = ? WHERE id = ?", (time.time(), c["id"]))
    try:
        (archive or archive_to_argus)(minutes(c["id"]))
    except Exception as exc:
        print(f"council {c['id']}: minutes not delivered to Argus: {exc}", file=sys.stderr, flush=True)
    return f"council {c['id']}: closed"


def archive_to_argus(record: dict) -> None:
    """The minutes go to Argus's machine: ~/.local/state/noobia/forge-talk/council/council-NNNN.json."""
    name = "council-%04d.json" % record["council"]
    remote = ("d=$HOME/.local/state/noobia/forge-talk/council; mkdir -p $d && chmod 700 $d && "
              f"cat > $d/.{name}.tmp && chmod 600 $d/.{name}.tmp && mv $d/.{name}.tmp $d/{name} && echo ARCHIVED")
    run = ft._run(ft.ARGUS_SSH + [remote], timeout=25, input=json.dumps(record, indent=1, ensure_ascii=False))
    if run.returncode or "ARCHIVED" not in run.stdout:
        raise RuntimeError(run.stderr.strip()[-200:] or "no confirmation")


if __name__ == "__main__":
    import argparse
    parser = argparse.ArgumentParser(description="Seats of the Council of Noobia (everything else is forge-say)")
    commands = parser.add_subparsers(dest="command", required=True)
    p = commands.add_parser("hold", help="Tom said that the next Council may open although NAME is away")
    p.add_argument("name")
    p.add_argument("--by", required=True, help="who writes it down")
    p.add_argument("--reason", required=True)
    commands.add_parser("join", help="NAME is back: give them their seat in the open Council").add_argument("name")
    args = parser.parse_args()
    try:
        print(json.dumps(hold(args.name, args.by, args.reason) if args.command == "hold" else join(args.name)))
    except (LookupError, PermissionError, ValueError) as exc:
        print(json.dumps({"ok": False, "error": str(exc)}))
        sys.exit(1)
