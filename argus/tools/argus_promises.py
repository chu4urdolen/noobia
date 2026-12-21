#!/usr/bin/env python3
"""Argus's promises ledger tools.
Subcommands:
  harvest  Scan forge notes and the local forge-talk capture for promise-like
           text and output JSON candidates, strongest first-person signal first.
  open     List open promises from the archive JSONL files, by promisee and age.
"""
import argparse, json, os, re, sys
from collections import Counter
from datetime import datetime, timezone, timedelta
from zoneinfo import ZoneInfo

NOOBIA = os.environ.get("NOOBIA", "/noobia")
DB = os.environ.get("HISTORY_DB", "/noobia/argus/data/history.sqlite3")
PROMISES_ROOT = os.environ.get("PROMISES_ROOT", "/noobia/archive/promises")

CHAT_LOG = os.environ.get("PROMISES_CHAT_LOG", "/noobia/argus/data/web_chat_log.jsonl")

# Strong: first-person commitments. These are what actually make a line a promise.
STRONG_RE = re.compile(
    r"\bI(?:'ll| will| am going to| intend to)\s+[a-z]"
    r"|\bwe(?:'ll| will)\s+[a-z]"
    r"|\bpromis(e|ed|es|ing)\b",
    re.I,
)
# Weak: timing/condition phrases. They pull in work/plan/status text and must NOT,
# by themselves, mark a line as a promise.
WEAK_RE = re.compile(
    r"\bwait[s]?\s+for\b|\bwhen\s+.{0,60}?\s+then\b|\bafter\s+.{0,60}?\s+I\b",
    re.I,
)
# Named promisees (a Noob, the human, or the republic) as a review hint.
PROMISEE_RE = re.compile(
    r"\b(gwyn|banshee|iris|lynx|rose|dushich|aria|argus|tom|noobia)\b",
    re.I,
)

KINDS = ("observation", "inference", "implementation", "imagination")


def load_forge_notes():
    """Yield (stable_key, occurred_at, project, actor, note_text) from the historian DB."""
    import sqlite3
    c = sqlite3.connect(DB)
    rows = c.execute(
        "SELECT stable_key, occurred_at, project, actor, raw_json "
        "FROM forge_records WHERE kind='note' ORDER BY occurred_at"
    ).fetchall()
    c.close()
    for key, occ, proj, actor, raw in rows:
        text = json.loads(raw).get("note", "")
        yield key, occ, proj, actor, text


def _signal(text):
    """'strong' = first-person commitment; 'weak' = only a timing/condition
    phrase (candidate noise); 'none' = neither."""
    if STRONG_RE.search(text):
        return "strong"
    if WEAK_RE.search(text):
        return "weak"
    return "none"


def _promisee_hint(text, actor):
    """Noob names present other than the speaker, plus an implicit you/me mark."""
    actor_l = (actor or "").lower()
    hint = sorted({n.lower() for n in PROMISEE_RE.findall(text)} - {actor_l})
    if re.search(r"\b(you|me|my)\b", text, re.I):
        hint.append("implicit(you/me)")
    return hint


def load_chat():
    """Yield (n, occurred_iso, actor, text) from the local forge-talk capture
    (Argus's web_chat_log.jsonl). Each entry's 'text' is the incoming Noob
    message; the leading 'Name:' token is the speaker."""
    if not CHAT_LOG or not os.path.exists(CHAT_LOG):
        return
    for line in open(CHAT_LOG, encoding="utf-8", errors="replace"):
        line = line.strip()
        if not line:
            continue
        try:
            rec = json.loads(line)
        except json.JSONDecodeError:
            continue
        text = rec.get("text", "")
        if not text:
            continue
        at = rec.get("at")
        iso = datetime.fromtimestamp(at, tz=timezone.utc).astimezone().isoformat() if at else None
        m = re.match(r"^\s*([A-Za-z]+):", text)
        yield rec.get("n"), iso, (m.group(1) if m else ""), text


def harvest():
    """Scan forge notes and the local forge-talk capture for promise-like text
    and output JSON candidates, strongest first-person signal first."""
    candidates = []
    for key, occ, proj, actor, text in load_forge_notes():
        sig = _signal(text)
        if sig == "none":
            continue
        candidates.append({
            "source": "note",
            "stable_key": key,
            "occurred_at": occ,
            "project": proj or "",
            "actor": actor or "",
            "signal": sig,
            "promisee_hint": _promisee_hint(text, actor),
            "text": text,
        })
    for n, iso, actor, text in load_chat():
        sig = _signal(text)
        if sig == "none":
            continue
        candidates.append({
            "source": "chat",
            "stable_key": f"chat:{n}",
            "occurred_at": iso,
            "project": "",
            "actor": actor or "",
            "signal": sig,
            "promisee_hint": _promisee_hint(text, actor),
            "text": text,
        })
    order = {"strong": 0, "weak": 1, "none": 2}
    candidates.sort(key=lambda c: (order[c["signal"]], c.get("occurred_at") or ""))
    for c in candidates:
        print(json.dumps(c))


def list_open_promises():
    """Read /noobia/archive/promises/YYYY/YYYY-MM.jsonl and list promises whose
    standing is 'open' or that have no real step yet, grouped by promisee and age.
    A 'corrected' step fixes an earlier step's record and is not a standing, so it is
    skipped when the standing is found (a promise with only a corrected step stays open)."""
    import pathlib
    root = pathlib.Path(PROMISES_ROOT)
    if not root.exists():
        print(f"no promises root at {root}", file=sys.stderr)
        return

    all_promises = {}
    latest_step = {}   # promise_id -> (recorded_at, status)
    promise_age = {}   # promise_id -> age_key (year dir name)

    for year_dir in sorted(root.iterdir()):
        if not year_dir.is_dir():
            continue
        age_key = year_dir.name
        for file in sorted(year_dir.glob("*.jsonl")):
            for line in file.read_text(encoding="utf-8", errors="replace").splitlines():
                line = line.strip()
                if not line:
                    continue
                try:
                    rec = json.loads(line)
                except json.JSONDecodeError:
                    continue
                pid = rec.get("promise_id")
                if not pid:
                    continue
                if rec.get("record") == "promise":
                    all_promises[pid] = rec
                    promise_age[pid] = age_key
                elif rec.get("record") == "step":
                    # A "corrected" step fixes an earlier step's record (e.g. provenance);
                    # it is not a standing of the promise, so it never sets the standing.
                    if rec.get("status") == "corrected":
                        continue
                    cur = latest_step.get(pid)
                    if cur is None or rec.get("recorded_at", "") > cur[0]:
                        latest_step[pid] = (rec.get("recorded_at", ""), rec.get("status", "open"))

    open_promises = []
    for pid, promise in all_promises.items():
        rs = latest_step.get(pid)
        status = rs[1] if rs is not None else "open"
        if status == "open":
            promisee = promise.get("promisee", [])
            if not isinstance(promisee, list):
                promisee = [promisee]
            promisee_str = ", ".join(p if p else "" for p in promisee)
            open_promises.append({
                "promise_id": pid,
                "promisee": promisee_str,
                "age_key": promise_age.get(pid, "unknown"),
                "promised_at": promise.get("promised_at", ""),
                "what": promise.get("what", ""),
                "status": "open",
            })

    age_order = {}
    for i, a in enumerate(sorted(set(promise_age.values()), reverse=True)):
        age_order[a] = i
    open_promises.sort(key=lambda p: (age_order.get(p["age_key"], 99), p["promisee"].lower()))

    for p in open_promises:
        print(json.dumps(p))


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command")

    # harvest subcommand
    harvest_p = sub.add_parser("harvest", help="Scan forge notes for promise-like text and output JSON candidates.")
    harvest_p.set_defaults(func=harvest)

    # open subcommand
    open_p = sub.add_parser("open", help="List open promises from the archive JSONL files, by promisee and age.")
    open_p.set_defaults(func=list_open_promises)

    args = ap.parse_args()
    if not args.command:
        ap.print_help()
        sys.exit(1)
    args.func()


if __name__ == "__main__":
    main()
