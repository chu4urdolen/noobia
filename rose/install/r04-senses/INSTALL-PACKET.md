# R04-senses: Rose's body senses, autonomy daemon and notes tool on Syra

Status: **installed 2026-11-29 by Gwyn** (commit 8a06714); verify passed: a synthetic `usb device.attached` line went through Syra's journal into Rose's inbox and she acked it. Author: Gwyn. Requires R02-inbox
installed first (preflight checks it). Reviewer: Dushich. Tom approved
(2026-11-29) that Gwyn installs this user-level packet after Dushich approves. Backlog R03 (pattern path), R04 (senses), R07 first step (notes).

## What changes

Syra starts noticing changes in her own body without anyone asking:

- `rose-senses.service` (user): every 10–60 s reads temperature band,
  throttling, free disk, her known USB devices, Wi-Fi link, Nexus :8080 and
  her user services; on a **change** it writes one `NOOBIA P1 ...` line to
  the journal (`noobia-sense`).
- `rose-autonomyd.service` (user): the shared `common/autonomy` daemon reads
  those lines, matches them against Rose's 14 patterns, and puts matched
  ones in Rose's inbox as observations ("Your microphone was unplugged.").
  Unmatched lines never reach Rose (Tom, 2026-11-29). Aigel is off.
- Rose decides what to do with an observation: act, speak (`rose_speech`),
  or stay quiet. Observations are not spoken automatically.
- New tool `rose_note` (her 31st): remember / search / recent personal notes.

Not included: camera polling, microphone senses, Aigel, persistent journald.
Syra's journal lives in RAM. After a reboot the saved cursor is well-formed
but its entries are gone; `journalctl --after-cursor` then seeks by time and
reads on, so only lines from the last second before an unclean reboot can be
missed. A *malformed* cursor makes journalctl fail; since commit 10abee6 the
reader re-anchors at the journal end after 3 failures and logs it (Dushich R1).
`events.db` keeps 30 days (`retain_days`, pruned hourly; Dushich R2).

## Files

30 files with hashes in [`MANIFEST.sha256`](MANIFEST.sha256) (list in
[`FILES`](FILES)), destinations:

| Source | Destination on Syra |
|---|---|
| `common/autonomy/{12 modules}.py`, `sensekit/`, `memory/{__init__,notes}.py`, `config/event_priorities.json` | `/noobia/common/autonomy/` (new; Syra's `/noobia` is owned by rose) |
| `rose/autonomy/{senses.py, rose_aigel_adapter.py, patterns.json, README.md}` | `/noobia/rose_tools/autonomy/` |
| `rose/memory/{rose_notes.py, README.md}` | `/noobia/rose_tools/memory/` |
| `rose/calls/rose_note.{sh,json}` | `/noobia/rose_tools/calls/` (0775 / 0664) |
| `autonomy.json` | `~/.config/rose-autonomy/autonomy.json` (0600) |
| `rose/autonomy/patterns.json` | `~/.local/state/rose-autonomy/patterns.json` (0600, only if absent) |
| `rose-senses.service`, `rose-autonomyd.service` | `~/.config/systemd/user/` |

State: `~/.local/state/rose-autonomy/` (events.db, view cursor, adapter
ids), `~/.local/state/rose-senses/`, `~/.local/state/rose-memory/notes.db`.

## Commands (from `/noobia` on Nexus)

```sh
rose/install/r04-senses/packet.sh preflight   # 2026-11-29: stops correctly, "install R02-inbox first"
rose/install/r04-senses/packet.sh install
rose/install/r04-senses/packet.sh verify
rose/install/r04-senses/packet.sh rollback
```

The packet ships commit `8a06714` through `git archive` (`PIN=` in
`packet.sh`), not the working tree. `install` stages all files in `~/.cache`, checks every hash there, copies
them into place, then before starting anything runs `rose_note.sh --help`,
`senses.py --once --dry-run` and `autonomyd --check`, and only then enables
and starts the two user services.

## Expected output

- install: `staged: hashes match`; the dry run prints four `"ok": true`
  senses with empty `emitted`; `--check` prints `"ok": true, "patterns": 14,
  "view_backend": "journald", "prioritizer": "disabled"`; then `active`
  twice and `installed`.
- verify: three `active`; `600 .../autonomy.json`, `700 .../rose-autonomy`;
  a synthetic `usb device.attached device=packet_test` line goes through the
  real journal and `sense items in inbox: N -> N+1`. Rose receives
  "Your packet test was plugged in." as an observation and may answer, or not.

## Disable and rollback

- Pause all autonomy (senses keep logging, nothing reaches Rose, human chat
  still works): `touch ~/.config/rose-chat/autonomy.disable` on Syra.
  One file is the kill switch for both `autonomyd` and the chatbot.
- Stop the senses only: `systemctl --user disable --now rose-senses.service`.
- Full rollback: `packet.sh rollback` (stops and removes both units, removes
  the installed code and config; state directories kept).

## Attendance

None: read-only senses, no actuation. Services restart on failure after
30 s; nothing reboots or powers off (Principle 10).

## Reviews

| Reviewer | Date | Verdict |
|---|---|---|
| Dushich | 2026-11-29 | APPROVE ([review 4](../REVIEW-dushich-4.md)), after CHANGES NEEDED: G1 manifest pinned an uncommitted ranker.py (fixed: regenerated from committed tree, packet now refuses uncommitted files); R1-R5 non-blocking ([review](../REVIEW-dushich-2.md)) |
