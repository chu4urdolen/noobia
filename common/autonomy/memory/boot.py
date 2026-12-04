#!/usr/bin/env python3
"""Memory at agent start: the life-story sequence of AUTONOMOUS_NOOBS.md section 7.3.

Every Noob runs this when their agent starts (and at daily rollover if the
agent keeps running), before the agent's first turn:

  1. Load the last committed life-story checkpoint and the unchecked notes.
  2. Carry the previous Yesterday's identity-defining highlights into Life so far.
  3. Summarize each completed, unconsolidated day's original notes into the
     new Yesterday, oldest first (several missed days in order).
  4. Commit atomically: both summaries, the checkpoint, the processed marks.
     Today's notes stay pending (and searchable).
  5. Build the effective description, AGENTS.md + Life so far + Yesterday,
     into its own file; the permanent AGENTS.md is never overwritten.
  6. Leave a dated copy of the life story (Life so far, Yesterday) and the
     day's original notes in the Argus outbox for Argus to archive. Argus
     never receives AGENTS.md or the effective description: only the story.

Steps 1-4 are consolidate.py. This file adds 5 and 6 and wires everything
from the Noob's profile, so plugging in a new Noob is only a profile edit:

  /etc/noobia/noob.json
  {
    "name": "lynx",
    "timezone": "Europe/Sofia",
    "memory": {
      "notes_db":     "/var/lib/noobia/memory/notes.db",
      "life_story":   "/var/lib/noobia/memory/lifestory.json",
      "journal":      "/var/lib/noobia/memory/JOURNAL.md",
      "agents_md":    "/etc/noobia/AGENTS.md",
      "effective":    "/var/lib/noobia/memory/EFFECTIVE_AGENT.md",
      "argus_outbox": "/var/lib/noobia/memory/argus-outbox",
      "seed":         "I am Lynx, ...",          (first line of Life so far)
      "brain":        "/etc/lynx/brain.json"     (backends for summaries)
    }
  }

Missing keys default to <dir of notes_db>/... . Summaries use only the
Nexus and local tiers of the brain backends: personal notes never go to a
cloud model. The boot never blocks: if no backend answers, the days stay
pending, the effective description is built from the last checkpoint, and
the result says so (offline continuity, B14).

    python3 -m common.autonomy.memory.boot [--profile /etc/noobia/noob.json] [--dry-run] [--json]
    python3 -m common.autonomy.memory.boot --follow   # at start, then at every local midnight

--follow is for a Noob's agent service: it runs the sequence at agent start
and again at each daily rollover (a few minutes after local midnight) for as
long as the agent keeps running.

The agent reads the effective description from `effective` (or calls
`effective_description(profile)` in-process).
"""

from __future__ import annotations

import argparse
from datetime import datetime
import json
import os
from pathlib import Path
import sys
import time
import urllib.request
from zoneinfo import ZoneInfo

if __package__ in (None, ""):
    sys.path.insert(0, str(Path(__file__).resolve().parent))
    sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
    import consolidate  # type: ignore
    import noob as noob_config  # type: ignore
else:
    from . import consolidate
    from .. import noob as noob_config

DEFAULT_PROFILE = "/etc/noobia/noob.json"
PRIVATE_TIERS = ("nexus", "local")   # never send personal notes to a cloud tier


# -- configuration from the profile ------------------------------------------------------
def memory_config(profile: dict) -> dict:
    """What the memory sequence needs. A version-2 config comes from the one loader
    (noob.py: memory.db, identity, private brain); a version-1 profile keeps its files."""
    if profile.get("version") == 2:
        noob = noob_config.Noob(str(profile.get("name", "noob")), noob_config._merge(noob_config.DEFAULTS, profile))
        mem = noob.config.get("memory") or {}
        root = noob.memory_db.parent
        name = noob.name
        return {
            "name": name.capitalize() if name.islower() else name,
            "timezone": noob.timezone,
            "memory_db": str(noob.memory_db),
            "notes_db": str(noob.memory_db),
            "life_story": None,
            "agents_md": str(noob.agents_md),
            "effective": mem.get("effective") or f"{root}/EFFECTIVE_AGENT.md",
            "argus_outbox": mem.get("argus_outbox") or f"{root}/argus-outbox",
            "seed": mem.get("seed") or f"I am {name.capitalize()}, a free inhabitant of Noobia.",
            "brain": noob.brain_backends(private=True),
        }
    mem = dict(profile.get("memory") or {})
    paths = profile.get("paths") or {}
    notes_db = mem.get("notes_db") or paths.get("notes_db")
    if not notes_db:
        raise ValueError("profile has no memory.notes_db")
    root = os.path.dirname(notes_db)
    name = str(profile.get("name", "noob"))
    return {
        "name": name.capitalize() if name.islower() else name,
        "timezone": profile.get("timezone", "Europe/Sofia"),
        "notes_db": notes_db,
        "life_story": mem.get("life_story") or f"{root}/lifestory.json",
        "journal": mem.get("journal") or paths.get("journal") or f"{root}/JOURNAL.md",
        "agents_md": mem.get("agents_md") or f"{root}/AGENTS.md",
        "effective": mem.get("effective") or f"{root}/EFFECTIVE_AGENT.md",
        "argus_outbox": mem.get("argus_outbox") or f"{root}/argus-outbox",
        "seed": mem.get("seed") or f"I am {name.capitalize()}, a free inhabitant of Noobia.",
        "brain": mem.get("brain") or f"/etc/{name.lower()}/brain.json",
    }


# -- inference from the Noob's own brain backends ---------------------------------------------
MEMORY_TIMEOUT_S = 600.0  # per summary: Qwen on Nexus serves one request at a time and
                          # often queues minutes; this runs in the background, so waiting is fine
RETRY_S = 1800            # Nexus did not answer: try again in 30 min, not at midnight


def brain_infer(brain_path, timeout_cap: float = MEMORY_TIMEOUT_S):
    """infer_fn(prompt, context_size) over the first private backend that answers, or None."""
    try:
        backends = (brain_path if isinstance(brain_path, list)  # from the one loader
                    else json.loads(Path(brain_path).read_text(encoding="utf-8")).get("backends", []))
    except (OSError, ValueError):
        return None
    usable = [b for b in backends if b.get("tier") in PRIVATE_TIERS and b.get("base_url")]
    if not usable:
        return None

    def infer(prompt: str, context_size: int) -> str:
        errors = []
        for b in usable:
            key = None
            if b.get("key_path") and Path(b["key_path"]).is_file():
                key = Path(b["key_path"]).read_text(encoding="utf-8").strip() or None
            body = json.dumps({"model": b.get("model", "qwen3.8:27b"), "stream": False,
                               "messages": [{"role": "user", "content": prompt}]}).encode("utf-8")
            headers = {"Content-Type": "application/json", **({"Authorization": f"Bearer {key}"} if key else {})}
            request = urllib.request.Request(b["base_url"].rstrip("/") + "/chat/completions", data=body,
                                             headers=headers, method="POST")
            try:
                with urllib.request.urlopen(request, timeout=min(timeout_cap, max(MEMORY_TIMEOUT_S, float(b.get("timeout_s", 60))))) as r:
                    reply = json.loads(r.read().decode("utf-8"))
                return reply["choices"][0]["message"]["content"].strip()
            except (OSError, ValueError, KeyError, IndexError) as exc:
                errors.append(f"{b.get('name')}: {exc}")
        raise OSError("no private brain answered: " + "; ".join(errors))
    return infer


# -- steps 5 and 6 -------------------------------------------------------------------------------
def _atomic_write(path: str, text: str) -> None:
    Path(path).parent.mkdir(parents=True, exist_ok=True)
    tmp = f"{path}.tmp"
    with open(tmp, "w", encoding="utf-8") as f:
        f.write(text)
        f.flush()
        os.fsync(f.fileno())
    os.chmod(tmp, 0o600)
    os.replace(tmp, path)


def effective_description(cfg: dict, state: dict | None) -> str:
    """AGENTS.md + Life so far + Yesterday (section 7.3, step 5)."""
    permanent = Path(cfg["agents_md"]).read_text(encoding="utf-8").strip() if Path(cfg["agents_md"]).is_file() else ""
    state = state or {}
    parts = [permanent, "", "## Life so far", (state.get("life_so_far") or cfg["seed"]).strip()]
    if (state.get("yesterday") or "").strip():
        day = state.get("last_checkpoint_day") or ""
        parts += ["", f"## Yesterday{f' ({day})' if day else ''}", state["yesterday"].strip()]
    return "\n".join(parts).strip() + "\n"


def argus_outbox(cfg: dict, state: dict, notes: list[dict], consolidated_days: list[str]) -> list[str]:
    """A dated archive copy per consolidated day: the life story and that day's original notes.
    Never AGENTS.md or the effective description (Noob: Argus gets just the life story)."""
    written = []
    by_id = {n["id"]: n for n in notes}
    history = {h["day"]: h for h in state.get("history", []) if not h.get("late")}
    for day in consolidated_days:
        entry = history.get(day, {})
        record = {"noob": cfg["name"], "day": day, "archived_for": "argus", "created_at": time.time(),
                  "life_so_far": state.get("life_so_far", ""),
                  "yesterday": state.get("yesterday", "") if state.get("last_checkpoint_day") == day else None,
                  "notes": [by_id[i] for i in entry.get("note_ids", []) if i in by_id]}
        path = f"{cfg['argus_outbox']}/lifestory-{cfg['name'].lower()}-{day}.json"
        _atomic_write(path, json.dumps(record, indent=2, ensure_ascii=False))
        written.append(path)
    return written


# -- the whole sequence ----------------------------------------------------------------------------
def run(profile: dict, infer_fn=None, today: str | None = None, dry_run: bool = False, log=lambda *a: None) -> dict:
    cfg = memory_config(profile)
    consolidate.TZ = ZoneInfo(cfg["timezone"])
    store = (consolidate.DbStore(cfg["memory_db"]) if cfg.get("memory_db")
             else consolidate.Store(cfg["notes_db"], cfg["life_story"]))
    infer = infer_fn or brain_infer(cfg["brain"])
    result = {"noob": cfg["name"], "effective": cfg["effective"], "dry_run": dry_run}
    if infer is None:
        result["consolidation"] = {"skipped": "no private brain backend configured"}
    else:
        try:
            result["consolidation"] = consolidate.consolidate(store, cfg["name"], cfg["seed"], today=today,
                                                              dry_run=dry_run, infer_fn=infer, log=log)
        except (OSError, RuntimeError) as exc:  # offline: keep every note pending, carry on booting
            result["consolidation"] = {"skipped": f"inference unavailable: {exc}"}
    data = store.read()
    text = effective_description(cfg, data["state"])
    result["checkpoint"] = (data["state"] or {}).get("last_checkpoint_day", "")
    result["effective_chars"] = len(text)
    days = [d["day"] for d in (result["consolidation"].get("consolidated") or [])]
    if not dry_run:
        _atomic_write(cfg["effective"], text)
        result["argus_outbox"] = argus_outbox(cfg, data["state"] or {}, data["notes"], days) if days else []
    return result


ROLLOVER_DELAY_S = 300   # a few minutes after midnight, so late-evening notes have landed


def seconds_to_rollover(now: datetime, delay_s: int = ROLLOVER_DELAY_S) -> float:
    """Seconds from `now` (aware, local) until the next local midnight plus delay_s."""
    from datetime import timedelta
    midnight = (now + timedelta(days=1)).replace(hour=0, minute=0, second=0, microsecond=0)
    return max(60.0, (midnight - now).total_seconds() + delay_s)


def follow(profile_path: str, sleep=time.sleep, clock=None, rounds: int | None = None) -> None:
    """Run at start, then after every local midnight; one failure never stops the loop."""
    done = 0
    while rounds is None or done < rounds:
        try:
            profile = json.loads(Path(profile_path).read_text(encoding="utf-8"))
            result = run(profile)
            pending = "inference unavailable" in str(result.get("consolidation", {}).get("skipped", ""))
            print(json.dumps({"at": time.time(), **result}, ensure_ascii=False), flush=True)
            tz = ZoneInfo(profile.get("timezone", "Europe/Sofia"))
        except Exception as exc:  # noqa: BLE001 - keep following
            pending = False
            print(json.dumps({"at": time.time(), "error": f"{type(exc).__name__}: {exc}"}), flush=True)
            tz = ZoneInfo("Europe/Sofia")
        done += 1
        if rounds is not None and done >= rounds:
            break
        until_rollover = seconds_to_rollover((clock or (lambda: datetime.now(tz)))())
        sleep(min(RETRY_S, until_rollover) if pending else until_rollover)


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="memory-boot", description=__doc__.split("\n")[0])
    ap.add_argument("--profile", default=DEFAULT_PROFILE)
    ap.add_argument("--dry-run", action="store_true", help="consolidate nothing, write nothing")
    ap.add_argument("--json", action="store_true")
    ap.add_argument("--follow", action="store_true", help="run now, then at every local midnight (agent service)")
    args = ap.parse_args(argv)
    if args.follow:
        follow(args.profile)
        return 0
    try:
        profile = json.loads(Path(args.profile).read_text(encoding="utf-8"))
        result = run(profile, dry_run=args.dry_run, log=(lambda *a: None) if args.json else print)
    except (OSError, ValueError) as exc:
        print(f"memory-boot: {exc}")
        return 1
    if args.json:
        print(json.dumps(result, ensure_ascii=False))
    else:
        c = result["consolidation"]
        what = (c["skipped"] if "skipped" in c else
                f"{len(c['consolidated'])} day(s) consolidated, {c['today_pending']} of today's notes pending"
                + (f", late days waiting: {', '.join(c['late'])}" if c.get("late") else ""))
        print(f"{result['noob']}: {what}; checkpoint {result['checkpoint'] or '-'}; "
              f"effective description {result['effective_chars']} chars -> {result['effective']}"
              + (" (dry run)" if args.dry_run else ""))
    return 0


if __name__ == "__main__":
    sys.exit(main())
