#!/usr/bin/env python3
"""Opt-in readiness gate for Solo Dushich's manual /compact command.

This program never sends input to Codex. Dushich runs prepare during a turn,
then types /compact himself at the idle prompt. A bounded watcher records an
actual compaction event, rather than a mere request, in his private journal.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from uuid import uuid4


ROOT = Path(os.environ.get("NOOBIA", "/noobia"))
STATE = ROOT / "dushich/solo/private/compactions"
SESSIONS = ROOT / "dushich/solo/private/codex/sessions"
REQUIRED = ("Active task:", "Key hashes:", "Open gates and owners:")
HEX_HASH = re.compile(r"\b[0-9a-f]{7,64}\b", re.I)


def command(*args: str) -> str:
    result = subprocess.run(args, cwd=ROOT, text=True, capture_output=True, timeout=20)
    if result.returncode:
        raise RuntimeError(f"{args[0]} failed: {result.stderr.strip()[:250]}")
    return result.stdout


def checkpoint(value: str) -> dict:
    """Require a recent forge note or Dushich journal entry by its exact id."""
    if value.startswith("journal:"):
        parts = value.split(":")
        if len(parts) != 3 or not parts[2].isdigit():
            raise ValueError("journal checkpoint must be journal:YYYY-MM-DD:ENTRY_ID")
        day, ident = parts[1], int(parts[2])
        rows = json.loads(command("noobia-journal", "--noob", "dushich", "list", "--date", day))
        row = next((entry for entry in rows if entry.get("id") == ident), None)
        if row is None:
            raise ValueError("Dushich journal checkpoint was not found on that date")
        if datetime.now(timezone.utc).date() - datetime.fromisoformat(day).date() > timedelta(days=2):
            raise ValueError("journal checkpoint is older than two days")
        return {"label": value, "text": row["text"][:500]}
    try:
        project, number = value.rsplit(":", 1)
        ident = int(number)
    except (ValueError, TypeError):
        raise ValueError("checkpoint must be PROJECT:NOTE_ID") from None
    if not project or ident <= 0:
        raise ValueError("checkpoint must be PROJECT:NOTE_ID")
    notes = json.loads(command("forge-db", "--json", "note", "list", project))
    note = next((row for row in notes if row.get("id") == ident), None)
    if note is None or str(note.get("author", "")).casefold() != "dushich":
        raise ValueError("checkpoint note must exist and be authored by Dushich")
    created = datetime.fromisoformat(note["created_at"])
    if datetime.now(timezone.utc) - created > timedelta(days=2):
        raise ValueError("checkpoint note is older than two days; write a current checkpoint")
    return {"label": value, "text": note["note"][:500]}


def summary(value: str) -> str:
    value = value.strip()
    if len(value.encode("utf-8")) > 4000 or not all(label in value for label in REQUIRED):
        raise ValueError("summary needs Active task:, Key hashes:, Open gates and owners: (max 4 KB)")
    return value


def git_blockers(ignored: set[str]) -> list[str]:
    raw = command("git", "status", "--porcelain=v1", "-z", "--untracked-files=all")
    blocks = []
    for item in raw.split("\0"):
        if not item:
            continue
        code, path = item[:2], item[3:]
        if code == "??" and path in ignored:
            continue
        blocks.append(path)
    return blocks


def lock_blockers() -> list[str]:
    rows = json.loads(command("forge-db", "--json", "lock", "list"))
    if not isinstance(rows, list):
        return []  # forge-db prints the string "no locks held" when the table is empty
    return [row["path"] for row in rows if isinstance(row, dict)
            and str(row.get("holder", "")).casefold() == "dushich"]


def transcript() -> Path:
    paths = list(SESSIONS.rglob("*.jsonl"))
    if not paths:
        raise RuntimeError("no Solo transcript found")
    path = max(paths, key=lambda p: p.stat().st_mtime)
    if time.time() - path.stat().st_mtime > 180:
        raise RuntimeError("Solo transcript is not active; start a turn before preparing")
    return path


def save(path: Path, data: dict) -> None:
    STATE.mkdir(parents=True, exist_ok=True, mode=0o700)
    os.chmod(STATE, 0o700)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n")
    os.chmod(temporary, 0o600)
    temporary.replace(path)


def supersede_existing(source: Path) -> None:
    """A new prepare replaces earlier armed requests for this same transcript."""
    for path in STATE.glob("*.json"):
        try:
            data = json.loads(path.read_text())
        except (OSError, ValueError):
            continue
        if data.get("status") == "armed" and data.get("transcript") == str(source):
            data["status"] = "superseded"
            save(path, data)


def prepare(args: argparse.Namespace) -> int:
    # Open async work and undelivered verdicts cannot be inferred reliably from
    # Git. Require an explicit assertion, and verify the mechanical blockers.
    if not args.no_open_handoffs or not args.no_pending_verdicts:
        raise ValueError("refusing: affirm --no-open-handoffs and --no-pending-verdicts after checking")
    source = transcript()
    # Even a failed refresh must disarm an older READY result for this turn.
    supersede_existing(source)
    cp = checkpoint(args.checkpoint)
    handoff = summary(Path(args.summary_file).read_text(encoding="utf-8"))
    locks = lock_blockers()
    dirty = git_blockers(set(args.ignore_untracked))
    if locks or dirty:
        raise RuntimeError("refusing: " + "; ".join(
            (["held locks: " + ", ".join(locks[:8])] if locks else []) +
            (["uncommitted files: " + ", ".join(dirty[:8])] if dirty else [])))
    token = uuid4().hex[:12]
    receipt = STATE / f"{token}.json"
    data = {"id": token, "status": "armed", "checkpoint": cp, "summary": handoff,
            "transcript": str(source), "offset": source.stat().st_size,
            "requested_at": datetime.now(timezone.utc).isoformat()}
    save(receipt, data)
    subprocess.Popen([sys.executable, str(Path(__file__).resolve()), "watch", token],
                     cwd=ROOT, stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                     stderr=subprocess.DEVNULL, start_new_session=True)
    hashes = sorted(set(HEX_HASH.findall(handoff + "\n" + cp["text"])))
    print(f"READY {token}: checkpoint {cp['label']} (Dushich, recent).\n"
          f"Checkpoint excerpt: {cp['text'][:250]}\n"
          f"Hashes found: {', '.join(hashes) if hashes else 'none named'}\n"
          f"Saved handoff ({len(handoff.encode())} bytes):\n{handoff}\n"
          f"Finish this turn, then type /compact yourself at the idle Solo prompt.\n"
          f"Receipt: {receipt}. Only a confirmed compaction is journaled.")
    return 0


def watch(token: str) -> int:
    receipt = STATE / f"{token}.json"
    data = json.loads(receipt.read_text())
    source = Path(data["transcript"])
    offset = data["offset"]
    deadline = time.monotonic() + 3600
    completed_turn = False
    while time.monotonic() < deadline:
        if json.loads(receipt.read_text()).get("status") != "armed":
            return 0
        try:
            with source.open(encoding="utf-8") as stream:
                stream.seek(offset)
                lines = stream.readlines()
                offset = stream.tell()
        except OSError:
            time.sleep(2)
            continue
        for line in lines:
            try:
                event = json.loads(line)
            except json.JSONDecodeError:
                continue
            if event.get("type") == "event_msg" and event.get("payload", {}).get("type") == "task_complete":
                completed_turn = True
            if event.get("type") != "compacted" or not completed_turn:
                continue
            if json.loads(receipt.read_text()).get("status") != "armed":
                return 0
            entry = (f"Solo context compacted by Dushich, receipt {token}; "
                     f"checkpoint {data['checkpoint']['label']}; "
                     f"handoff {receipt}.")
            try:
                command("noobia-journal", "--noob", "dushich", "add", entry)
            except Exception as exc:
                data.update(status="journal_failed", error=str(exc), compacted_at=event.get("timestamp"))
            else:
                data.update(status="compacted", compacted_at=event.get("timestamp"))
            save(receipt, data)
            return 0
        time.sleep(2)
    data.update(status="expired", error="no compacted event in one hour")
    save(receipt, data)
    return 1


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    subs = parser.add_subparsers(dest="action", required=True)
    p = subs.add_parser("prepare", help="check readiness; Dushich then types /compact")
    p.add_argument("--checkpoint", required=True,
                   help="recent Dushich forge note PROJECT:NOTE_ID or journal:YYYY-MM-DD:ENTRY_ID")
    p.add_argument("--summary-file", required=True, help="private <=4 KB continuity summary")
    p.add_argument("--no-open-handoffs", action="store_true", help="affirm no async handoff/ask is unfinished")
    p.add_argument("--no-pending-verdicts", action="store_true", help="affirm no review verdict awaits delivery")
    p.add_argument("--ignore-untracked", action="append", default=[], metavar="PATH",
                   help="exact unrelated untracked path after inspecting it")
    w = subs.add_parser("watch", help=argparse.SUPPRESS)
    w.add_argument("token")
    s = subs.add_parser("status")
    s.add_argument("token")
    args = parser.parse_args()
    if args.action == "prepare":
        return prepare(args)
    if args.action == "watch":
        if not re.fullmatch(r"[0-9a-f]{12}", args.token):
            raise ValueError("invalid token")
        return watch(args.token)
    if not re.fullmatch(r"[0-9a-f]{12}", args.token):
        raise ValueError("invalid token")
    data = json.loads((STATE / f"{args.token}.json").read_text())
    print(f"{args.token}: {data['status']}; checkpoint {data['checkpoint']['label']}")
    return 0


if __name__ == "__main__":
    try:
        raise SystemExit(main())
    except (ValueError, RuntimeError, OSError) as exc:
        print(f"Solo compact: {exc}", file=sys.stderr)
        raise SystemExit(2)
