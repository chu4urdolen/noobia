# R05–R08 bundle: Nexus-first thinking, jobs, life story, reflexes

Status: **installed 2026-11-29 by Gwyn**; verify passed; first human turn answered on `backend=nexus` in 17 s. Author: Gwyn. Reviewer: Dushich.
Requires R02-inbox and R04-senses live (preflight checks both). Tom's
decisions, 2026-11-29: Nexus first, OpenAI fallback; one reviewer; Gwyn
installs after Dushich approves. Replaces the separate `r05-backends` draft.

Ships commit **`8bf48e5`** through `git archive` (`PIN=` in `packet.sh`):
30 files, hashes in [`MANIFEST.sha256`](MANIFEST.sha256), list in [`FILES`](FILES).

## What changes for Rose

| Backlog | Change |
|---|---|
| R05 | Thinks on Qwen on Nexus first, OpenAI when Nexus does not answer; never switches after a tool ran; waits in the inbox when nothing answers ([chatbot README](../../chatbot/README.md), "Inference backends") |
| R06 | Tool `rose_job`: background `net_check` / `disk_check`, result returns as an observation ([jobs](../../jobs/README.md)) |
| R07 | Tool `rose_memory`: Rose writes her Yesterday each day and chooses milestones for her Life so far; both are added to her description each turn. `clock` sense tells her a new day began ([memory](../../memory/README.md)) |
| R08 | Tool `rose_reflex` + user service `rose-reflexd`: scripts she writes that run on matching sense lines with no model; versioned, checked, rate limited, stoppable ([reflex](../../reflex/README.md)) |
| — | `agent.md`: environment facts only (where she thinks, memory, observations, jobs, reflexes); personality untouched |
| — | 3 new patterns: new day, reflex failed, reflex held back (merged into her live pattern store, existing hit counts kept) |

Tools on Syra: 31 → 34.

## Files and destinations

`rose/X` → `/noobia/rose_tools/X`; `common/autonomy/reflex/engine.py` →
`/noobia/common/autonomy/reflex/` (shared engine, unchanged code). Files it
replaces are hash-checked first ([`OLD.sha256`](OLD.sha256): R02 chatbot
files, R04's `rose_notes.py`, `senses.py`, `patterns.json`, two READMEs)
and backed up as `*.pre-b58`.

Private on Syra: `~/.config/rose-chat/nexus.key` (0600, Nexus's LAN
inference key, sent over SSH stdin, never printed); `settings.json` gains
`backends` (backup `settings.json.pre-b58`); live pattern store backup
`patterns.json.pre-b58`.

## Commands (from `/noobia` on Nexus)

```sh
rose/install/r05-r08-bundle/packet.sh preflight   # 2026-11-29: stops correctly at "rose-senses.service is not active" (R04 not yet live)
rose/install/r05-r08-bundle/packet.sh install
rose/install/r05-r08-bundle/packet.sh verify
rose/install/r05-r08-bundle/packet.sh rollback
```

`install`: stage and hash-check on Syra; run the chatbot, memory, jobs,
reflex and autonomy test suites on Syra against the staged code in a copy of
her layout (stop with nothing changed if any fails); back up; place files,
key, `backends`, new patterns, the reflexd unit; `senses --once --dry-run`
and `autonomyd --check`; restart rose-chat, rose-senses, rose-autonomyd;
enable rose-reflexd. Every service is checked one by one.

## Expected output

- install: `staged: hashes match`; `staged tests: chatbot, memory, jobs,
  reflex, autonomy OK`; `files in place`; `nexus key placed (0600)`;
  `settings: backends ['nexus', 'openai']`; `patterns added: ['rose-new-day',
  'rose-reflex-failed', 'rose-reflex-held'] total 17`; senses include
  `clock`; `autonomyd check ok True patterns 17`; four `... active`; `installed`.
- verify: `installed files match`; four `active`; `600` for settings and key;
  `{"ok": true, "reflexes": []}`; memory `(empty: no day consolidated yet)`;
  `tools: 34`. Then one human turn: its `reply` event says `"backend": "nexus"`.

## Disable and rollback

- OpenAI first again: reorder `backends` in `settings.json`.
- Reflexes only: `touch ~/.config/rose-chat/reflex.disable`.
  All autonomy: `touch ~/.config/rose-chat/autonomy.disable`.
- Full rollback: `packet.sh rollback` restores every `.pre-b58` file,
  settings and pattern store, removes the new files, key and reflexd unit,
  restarts the three services (back to R02 + R04).

## Attendance

None. Nothing actuates: jobs and senses are read-only, Rose has no
reflexes yet. One spoken reply during verify.

## Reviews

| Reviewer | Date | Verdict |
|---|---|---|
| Dushich | 2026-11-29 | APPROVE ([review 5](../REVIEW-dushich-5.md)); finding 1 fixed (preflight checks `common/autonomy/reflex` absent) |
