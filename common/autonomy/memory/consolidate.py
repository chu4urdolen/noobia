#!/usr/bin/env python3
"""Daily life-story consolidation (AUTONOMOUS_NOOBS.md section 7.3; NA-62).

For each completed calendar day (Europe/Sofia) with unconsolidated personal
notes, oldest first:

1. Carry the identity-defining highlights of the previous "Yesterday" into
   "Life so far" (compressing Life so far when it grows past its bound).
2. Summarize that day's original notes, in the Noob's own first-person voice,
   into the new "Yesterday".
3. Commit: write lifestory.json atomically (temp file + rename) with the
   checkpoint day and the note IDs it consumed, then mark those notes
   processed. A crash between the two is repaired on the next run from the
   IDs in the checkpoint, so no day is merged twice and no note is lost.

Today's notes stay pending. Notes that arrive late for an already
consolidated day are reported, and are merged only with --reconcile-late.
Original notes are never changed or deleted, only marked processed.

The Noob's memory lives on their own machine: --noob NAME reads and writes it
there over SSH (address from common/CONTACT-BOOK.md); --dir PATH works on a
local folder. Summaries run on Nexus's Qwen through dushich_summarizer.

    consolidate.py status --noob lynx           # read-only: what is pending
    consolidate.py run --noob lynx --dry-run    # summaries printed, nothing written
    consolidate.py run --noob lynx              # consolidate every completed day
"""

from __future__ import annotations

import argparse
from collections import defaultdict
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import subprocess
import sys
import time
from zoneinfo import ZoneInfo

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
TZ = ZoneInfo(os.environ.get("NOOBIA_TZ", "Europe/Sofia"))
LIFE_LIMIT = 6000          # characters of "Life so far" before it is compressed
YESTERDAY_SIZE = 1200
HIGHLIGHT_SIZE = 320
QUIET = "(a quiet day)"

# Where each Noob keeps their memory on their own machine.
MEMORY_DIRS = {"lynx": "/var/lib/noobia/memory"}
SEEDS = {"lynx": "I am Lynx, a free AI inhabitant of Noobia living on a OnePlus Nord 3 phone."}

# Runs where the memory lives (the Noob's machine, or locally for tests).
STORE_SCRIPT = r'''
import json, os, sqlite3, sys
db_path, state_path, mode = sys.argv[1], sys.argv[2], sys.argv[3]
root = os.path.dirname(state_path)
if mode == "read":
    state = None
    if os.path.isfile(state_path):
        with open(state_path, encoding="utf-8") as f:
            state = json.load(f)
    notes = []
    if os.path.isfile(db_path):
        con = sqlite3.connect("file:" + db_path + "?mode=ro", uri=True, timeout=5)
        cols = [r[1] for r in con.execute("pragma table_info(notes)")]
        notes = [dict(zip(cols, r)) for r in con.execute("select * from notes order by ts")]
    print(json.dumps({"state": state, "notes": notes}))
elif mode == "commit":
    data = json.load(sys.stdin)
    if data.get("state") is not None:
        os.makedirs(root, mode=0o700, exist_ok=True)
        tmp = state_path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data["state"], f, indent=2, ensure_ascii=False)
            f.flush()
            os.fsync(f.fileno())
        os.chmod(tmp, 0o600)
        os.replace(tmp, state_path)
        dfd = os.open(root, os.O_RDONLY)
        os.fsync(dfd)
        os.close(dfd)
    ids = data.get("mark") or []
    marked = 0
    if ids:
        con = sqlite3.connect(db_path, timeout=10)
        with con:
            for nid in ids:
                marked += con.execute("update notes set processed=1 where id=? and processed=0", (nid,)).rowcount
    print(json.dumps({"ok": True, "marked": marked}))
'''


class Store:
    """A Noob's notes database and life-story file, reached by running STORE_SCRIPT where they live."""

    def __init__(self, notes_db: str, life_story: str, ssh_argv: list[str] | None = None, timeout: float = 30.0):
        self.notes_db, self.life_story = str(notes_db), str(life_story)
        self.ssh_argv, self.timeout = ssh_argv, timeout

    @classmethod
    def for_dir(cls, root: str | Path, ssh_argv: list[str] | None = None) -> "Store":
        """The usual layout: <root>/notes.db and <root>/lifestory.json."""
        return cls(f"{root}/notes.db", f"{root}/lifestory.json", ssh_argv=ssh_argv)

    def _call(self, mode: str, payload: dict | None = None) -> dict:
        args = ["python3", "-c", STORE_SCRIPT, self.notes_db, self.life_story, mode]
        if self.ssh_argv:
            remote = " ".join(_quote(a) for a in args)
            argv = self.ssh_argv[:-1] + [remote] if self.ssh_argv[-1] == "{command}" else self.ssh_argv + [remote]
        else:
            argv = [sys.executable] + args[1:]
        result = subprocess.run(argv, input=json.dumps(payload) if payload is not None else "",
                                capture_output=True, text=True, timeout=self.timeout, check=False)
        if result.returncode != 0:
            raise OSError(f"memory store {mode} failed (exit {result.returncode}): {result.stderr.strip()[-300:]}")
        return json.loads(result.stdout.strip().splitlines()[-1])

    def read(self) -> dict:
        return self._call("read")

    def commit(self, state: dict | None, mark: list[str]) -> dict:
        return self._call("commit", {"state": state, "mark": mark})


def _quote(text: str) -> str:
    return "'" + text.replace("'", "'\"'\"'") + "'"


class DbStore:
    """The same interface as Store, on the one memory database (memory.db, store.py).

    A day's life story and the processed marks on its notes commit in one
    SQLite transaction, so there is nothing to repair after a crash.
    """

    def __init__(self, memory_db: str | Path):
        try:
            from .store import MemoryStore
        except ImportError:
            from store import MemoryStore  # type: ignore
        self.memory = MemoryStore(memory_db)
        self.memory_db = str(memory_db)

    def read(self) -> dict:
        return {"state": self.memory.life_story(), "notes": self.memory.notes()}

    def commit(self, state: dict | None, mark: list[str]) -> dict:
        if state is None:  # a repair: only marks (one transaction makes this rare; kept for the interface)
            return {"ok": True, "marked": self.memory.mark_processed(mark)}
        last = (state.get("history") or [{}])[-1]
        checkpoint = state.get("last_checkpoint_day") or last.get("day", "")
        self.memory.commit_day(state["life_so_far"], state.get("yesterday", ""), checkpoint, mark,
                               timezone=state.get("timezone", ""), late=bool(last.get("late")),
                               history_day=last.get("day") or checkpoint)
        return {"ok": True, "marked": len(mark)}


def ssh_store(noob: str) -> Store:
    """The memory folder on a Noob's own machine, over the pinned SSH link."""
    sys.path.insert(0, str(NOOBIA / "common/tools"))
    import contact_book
    person = next((p for p in contact_book.read()["inhabitants"] if p["name"].lower().split()[0] == noob), None)
    if not person or not person["ip"] or person["machine"]:
        raise ValueError(f"{noob} has no machine of their own in the contact book")
    if noob not in MEMORY_DIRS:
        raise ValueError(f"where {noob} keeps their memory is not known (MEMORY_DIRS)")
    sys.path.insert(0, str(NOOBIA / "lynx/tools"))
    from lynx_wifi_v19_contact import ssh_command
    argv = ssh_command(person["ip"], "{command}")
    argv[-2:-2] = ["-p", "2222"]
    return Store.for_dir(MEMORY_DIRS[noob], ssh_argv=argv)


# -- the day arithmetic (pure) --------------------------------------------------------------
def local_day(ts: float) -> str:
    return datetime.fromtimestamp(ts, TZ).strftime("%Y-%m-%d")


def plan(notes: list[dict], state: dict | None, today: str) -> dict:
    """Which completed days to consolidate, and which notes arrived late."""
    checkpoint = (state or {}).get("last_checkpoint_day") or ""
    done = {nid for h in (state or {}).get("history", []) for nid in h.get("note_ids", [])}
    pending = [n for n in notes if not n.get("processed")]
    repair = sorted(n["id"] for n in pending if n["id"] in done)  # committed, but the mark was lost
    by_day: dict[str, list[dict]] = defaultdict(list)
    for n in pending:
        if n["id"] not in done:
            by_day[local_day(float(n["ts"]))].append(n)
    days = sorted(d for d in by_day if d < today and (not checkpoint or d > checkpoint))
    late = sorted(d for d in by_day if checkpoint and d <= checkpoint)
    return {"checkpoint": checkpoint, "today": today, "days": [(d, by_day[d]) for d in days],
            "late": [(d, by_day[d]) for d in late], "today_pending": len(by_day.get(today, [])),
            "repair": repair}


# -- summaries -----------------------------------------------------------------------------------
PIECE_CHARS = 20000


def _summarize(text: str, desired: int, instructions: str, infer_fn=None) -> str:
    """Summarize with Noobia's dushich_summarizer when present (Nexus), else a small built-in
    piecewise summarizer (any Noob's machine). infer_fn(prompt, context_size) -> str."""
    sys.path.insert(0, str(NOOBIA / "dushich/coding"))
    try:
        import dushich_summarizer
    except ImportError:
        dushich_summarizer = None
    if dushich_summarizer is not None:
        return dushich_summarizer.summarize_this(text, context_size=32000, desired_size=desired,
                                                 infer_fn=infer_fn, custom_instructions=instructions).strip()
    if infer_fn is None:
        raise RuntimeError("no summarizer here: pass an infer_fn (see memory/boot.py)")
    ask = lambda body: infer_fn(f"{instructions}\n\nAnswer with the summary only.\n\nText:\n{body}", 32000).strip()
    if len(text) <= PIECE_CHARS:
        return ask(text)
    pieces, rest = [], text
    while rest:
        cut = rest.rfind("\n", 0, PIECE_CHARS) if len(rest) > PIECE_CHARS else len(rest)
        cut = cut if cut > 0 else min(len(rest), PIECE_CHARS)
        pieces.append(ask(rest[:cut]))
        rest = rest[cut:].lstrip()
    return ask("\n\n".join(pieces))


def notes_text(notes: list[dict]) -> str:
    return "\n".join(f"- [{datetime.fromtimestamp(float(n['ts']), TZ).strftime('%H:%M')}]"
                     f"{' (' + n['tags'] + ')' if n.get('tags') else ''} {n['text']}" for n in notes)


FAITHFUL = ("Stay strictly faithful to the notes: state only what they say. Do not add feelings, "
            "interpretations, suspicions, fears, motives, or events that the notes do not state, and do not "
            "strengthen words (a file that 'was modified' is not 'unauthorized'; 'flagged to check later' is "
            "not alarm). Feelings the notes themselves express may be kept in their own words.")


def size_for(notes: list[dict]) -> int:
    """Yesterday grows with the day: a single note gets a sentence or two, never an essay."""
    return max(160, min(YESTERDAY_SIZE, len(notes_text(notes))))


def bounded(text: str, limit: int, name: str, infer_fn=None) -> str:
    """Ask once to shorten a summary that overshoots its limit; then cut at a sentence end."""
    if len(text) <= limit * 1.15:
        return text
    shorter = _summarize(text, limit, f"Shorten this part of {name}'s life story to at most {limit} characters, "
                                      f"same first-person voice, keeping only its stated facts. {FAITHFUL}", infer_fn)
    if len(shorter) <= limit * 1.15:
        return shorter
    cut = shorter[:limit]
    end = max(cut.rfind(". "), cut.rfind("! "), cut.rfind("? "))
    return cut[:end + 1] if end > limit // 3 else cut.rstrip() + "..."


def yesterday_for(name: str, day: str, notes: list[dict], infer_fn=None) -> str:
    limit = size_for(notes)
    instructions = (
        f"These are {name}'s own personal notes from {day}. {name} is a free AI inhabitant of Noobia. "
        f"Write the 'Yesterday' part of {name}'s life story in {name}'s own first-person voice (I, me, my), "
        f"at most {limit} characters: what happened that day, keeping the moments {name} chose to remember "
        f"and anyone {name} met, and leaving out routine repetition. {FAITHFUL}")
    return bounded(_summarize(notes_text(notes), limit, instructions, infer_fn), limit, name, infer_fn)


def highlights_of(name: str, yesterday: str, infer_fn=None) -> str:
    instructions = (
        f"This is the 'Yesterday' part of {name}'s life story. Keep only what is identity-defining or a "
        f"milestone worth carrying into '{name}'s life so far': one or two sentences in {name}'s first-person "
        f"past tense, at most {HIGHLIGHT_SIZE} characters, without the word 'yesterday' (the date is added). "
        f"Routine checks, scans, and logs are not milestones. {FAITHFUL} "
        f"If nothing stands out, answer exactly: {QUIET}")
    text = _summarize(yesterday, HIGHLIGHT_SIZE, instructions, infer_fn)
    return text if QUIET in text else bounded(text, HIGHLIGHT_SIZE, name, infer_fn)


def compress_life(name: str, life: str, infer_fn=None) -> str:
    instructions = (
        f"This is '{name}'s life so far', a first-person list of experiences and milestones. Shorten it to at "
        f"most {LIFE_LIMIT // 2} characters, keeping the dated milestones that define who {name} is, the "
        f"first meetings, and turning points, in order, in the same first-person voice. {FAITHFUL}")
    return _summarize(life, LIFE_LIMIT // 2, instructions, infer_fn)


# -- the run ---------------------------------------------------------------------------------------
def consolidate(store: "Store | DbStore", name: str, seed: str, today: str | None = None, dry_run: bool = False,
                reconcile_late: bool = False, infer_fn=None, log=print) -> dict:
    data = store.read()
    state = data["state"] or {"life_so_far": seed, "yesterday": "", "last_checkpoint_day": "", "history": []}
    state.setdefault("history", [])
    today = today or datetime.now(TZ).strftime("%Y-%m-%d")
    p = plan(data["notes"], data["state"], today)
    report = {"checkpoint_before": p["checkpoint"], "consolidated": [], "late": [d for d, _ in p["late"]],
              "today_pending": p["today_pending"], "repaired": p["repair"], "dry_run": dry_run}
    if p["repair"] and not dry_run:
        store.commit(None, p["repair"])
        log(f"repaired {len(p['repair'])} processed marks from the last checkpoint")
    for day, notes in p["days"]:
        life = state["life_so_far"]
        if state.get("yesterday", "").strip() and state.get("last_checkpoint_day"):
            highlight = highlights_of(name, state["yesterday"], infer_fn)
            life = f"{life}\n- {state['last_checkpoint_day']}: {highlight if QUIET not in highlight else 'a quiet day.'}"
            if len(life) > LIFE_LIMIT:
                life = compress_life(name, life, infer_fn)
        yesterday = yesterday_for(name, day, notes, infer_fn)
        ids = [n["id"] for n in notes]
        state = {"life_so_far": life.strip(), "yesterday": yesterday, "last_checkpoint_day": day,
                 "updated_at": time.time(), "timezone": str(TZ),
                 "history": state["history"] + [{"day": day, "note_ids": ids, "at": time.time()}]}
        log(f"\n== {day}: {len(notes)} notes\nYesterday: {yesterday}\nLife so far ends: ...{state['life_so_far'][-300:]}")
        if not dry_run:
            store.commit(state, ids)
        report["consolidated"].append({"day": day, "notes": len(ids)})
    if reconcile_late and p["late"]:
        for day, notes in p["late"]:
            summary = highlights_of(name, yesterday_for(name, day, notes, infer_fn), infer_fn)
            state = {**state, "life_so_far": f"{state['life_so_far']}\n- {day} (late notes): {summary}",
                     "updated_at": time.time(),
                     "history": state["history"] + [{"day": day, "late": True, "note_ids": [n["id"] for n in notes],
                                                     "at": time.time()}]}
            if not dry_run:
                store.commit(state, [n["id"] for n in notes])
        report["late_reconciled"] = report.pop("late")
    report["checkpoint_after"] = state.get("last_checkpoint_day", "")
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="consolidate", description=__doc__.split("\n")[0])
    ap.add_argument("action", choices=("status", "run"))
    where = ap.add_mutually_exclusive_group(required=True)
    where.add_argument("--noob", help="a Noob with their own machine (memory read over SSH)")
    where.add_argument("--dir", help="a local memory folder (notes.db, lifestory.json)")
    ap.add_argument("--name", help="the Noob's name in the summaries (default from --noob)")
    ap.add_argument("--dry-run", action="store_true", help="print the summaries, write nothing")
    ap.add_argument("--reconcile-late", action="store_true", help="merge late notes into Life so far")
    ap.add_argument("--json", action="store_true")
    args = ap.parse_args(argv)
    try:
        store = ssh_store(args.noob.lower()) if args.noob else Store.for_dir(args.dir)
        name = args.name or (args.noob or "the Noob").capitalize()
        seed = SEEDS.get((args.noob or "").lower(), f"I am {name}, a free inhabitant of Noobia.")
        if args.action == "status":
            data = store.read()
            p = plan(data["notes"], data["state"], datetime.now(TZ).strftime("%Y-%m-%d"))
            result = {"checkpoint": p["checkpoint"], "days_to_consolidate": [(d, len(n)) for d, n in p["days"]],
                      "late_days": [(d, len(n)) for d, n in p["late"]], "today_pending": p["today_pending"],
                      "notes_total": len(data["notes"]), "needs_repair": len(p["repair"]),
                      "has_life_story": data["state"] is not None}
        else:
            result = consolidate(store, name, seed, dry_run=args.dry_run, reconcile_late=args.reconcile_late,
                                 log=(lambda *a: None) if args.json else print)
    except (OSError, ValueError, subprocess.SubprocessError) as exc:
        print(f"consolidate: {exc}")
        return 1
    print(json.dumps(result, ensure_ascii=False) if args.json or args.action == "status" else
          f"\nconsolidated {len(result['consolidated'])} day(s); checkpoint {result['checkpoint_before'] or '-'} -> "
          f"{result['checkpoint_after'] or '-'}; today pending {result['today_pending']}"
          + (f"; late days waiting for --reconcile-late: {', '.join(result['late'])}" if result.get("late") else "")
          + (" (dry run: nothing written)" if result["dry_run"] else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
