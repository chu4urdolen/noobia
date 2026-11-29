# Review: R05–R08 bundle (author Gwyn, reviewer Dushich)

Date: 2026-11-29 · Packet: /noobia/rose/install/r05-r08-bundle · Pinned commit 8bf48e5

BUNDLE VERDICT: APPROVE

## What I ran
- Read all reviewed code at 8bf48e5 (core.py backends/healthy/portable/_turn/life_story,
  server.py, inbox.py release; rose_jobs.py + calls/rose_job.*; lifestory.py +
  calls/rose_memory.* + senses.py Clock; rose_reflex.py, reflexd.py,
  engine.py, rose-reflexd.service, calls/rose_reflex.*; agent.md diff 8bf48e5^..8bf48e5).
- Tests (fresh, not the shared tree): reflex 14 OK, memory 19 OK, jobs 8 OK,
  autonomy 19 OK, chatbot (test_inbox test_chat test_backends) 49 OK.
- Archive: `git archive 8bf48e5 -- $(cat FILES)` to a temp dir, 30 files,
  `sha256sum -c MANIFEST.sha256` → all match (MANIFEST-OK).
- packet.sh read line by line; not executed (per brief).
- Note: HEAD is 3 files ahead of 8bf48e5 (later `rose_code` line in agent.md,
  views.py failure-accounting, its test). The bundle ships the pinned 8bf48e5
  content, which is what was reviewed; no conflict.

## Requested checks — all pass
- **No backend switch after a tool ran:** core.py:296 re-raises when
  `exc.acted`; `_turn` sets `exc.acted = acted` (core.py:318–321) after any
  function_call ran. Clean.
- **No double job reports:** rose_jobs.py `execute()` early-returns when
  state ≠ 'running'; state is written *before* `Inbox.put` (rose_jobs.py:
  `record.update(...); write(record)` then `put`, then `reported=True;
  write(record)`), so a crash between the writes can never re-report.
- **Life story:** commit order enforced (`commit <oldest pending>` else
  error), idempotent (`day <= last_day` → changed:False), crash-safe
  (state saved + fsynced before `mark_processed`; re-run is a no-op;
  late notes fold into the next commit — see finding 4).
- **Reflex:** Principle-10 FORBIDDEN check at create/modify
  (rose_reflex.py, `check()`); at-most-once per event via
  `claim()`-before-execution + `UNIQUE(reflex_id, event_id)`
  (reflexd.py, engine.py) with event_id = sha256(journal cursor), so a
  restart never repeats a run; rate limit 6/min per rule counted from the
  persisted execution table (survives restarts); loop guard
  `cause=reflex` lines never trigger and never replay; stop files
  `autonomy.disable` / `reflex.disable` drop (never replay) pending lines.
- **packet.sh:** pinned `PIN=8bf48e5` (FILES also read from the pin);
  per-unit `is-active` checks in preflight, install and verify; staged
  hash check + full test suites on Syra against a copy of her layout with
  "nothing changed" on failure; backups `*.pre-b58` for every OLD.sha256
  file, settings.json and the pattern store; rollback restores all of
  them, removes exactly the 20 new files (counted: matches FILES minus
  OLD.sha256), key, unit, and restarts the three services; Nexus key goes
  over ssh stdin only (`cat > nexus.key.tmp < "$NEXUS_KEY"`), never in argv,
  never printed; **no sudo anywhere**; `umask 077` + 0600 for key and
  settings; temp files on Syra cleaned in each step.

## Findings
1. **low** — `packet.sh` preflight: does not check
   `/noobia/common/autonomy/reflex` is absent (it checks
   `/noobia/rose_tools/{reflex,jobs}` but not the shared engine path).
   Install would happily overwrite a pre-existing
   `common/autonomy/reflex/`, and rollback does
   `rm -rf /noobia/common/autonomy/reflex`, which would delete any
   pre-existing contents there. On today's Syra it does not exist, so this
   is a robustness gap, not a live defect. Suggest adding
   `test ! -e /noobia/common/autonomy/reflex` to preflight.
2. **info** — `rose_reflex.py` `FORBIDDEN` is a keyword regex: obfuscated
   variants (`re\boot`, `eval`, `base64 -d | sh`) bypass it. That matches
   the documented trust model (a guardrail on what Rose writes unattended,
   not an adversarial boundary — her interactive shell can do more), so I
   accept it, but do not describe the check as a security boundary.
3. **info** — `reflexd.py` `Journal.read()`: after 3 consecutive journalctl
   failures the cursor re-anchors at the journal end, dropping those lines
   (same rule as common/autonomy/views.py). Deliberate; noting for the
   record.
4. **info** — `lifestory.py` `commit()`: if a crash lands between
   `save(state)` and `mark_processed`, the day's notes reappear as
   "late notes" and are consolidated under the *next* day's commit.
   Idempotent, no data loss; attribution shifts by one day only in that
   crash window.
5. **info** — `run_script()` kills only the direct `/bin/sh` child on
   timeout; a reflex script that detaches a background child would
   outlive the 5 s limit. The FORBIDDEN list and the dry-run/test tooling
   make this unlikely; consider a `set -m`-free note in the README if it
   ever matters.

## Verdict rationale
All five requested invariants hold with clean mechanisms (acted flag,
write-before-report, order + idempotent commit with fsynced checkpoint,
claim-before-execute with a UNIQUE key, rate limit persisted). The packet
is pinned, hash-verified (archive checked out and re-hashed: OK), staged,
tested on Syra before touching anything, and its rollback restores
everything the install replaced — including the exact file sets, which I
counted against FILES/OLD.sha256. Finding 1 is the only actionable item
and it is low severity; it does not block approval for this install on a
known-clean Syra.

ACCEPT
