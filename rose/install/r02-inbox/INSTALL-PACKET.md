# R02-inbox: Rose's durable inbox on Syra

Status: **installed 2026-11-29 by Gwyn**; verify passed, first turn `rose-0000000001` acked. Author: Gwyn. Tom approved preparing
the install on 2026-11-29. Reviewer: Dushich. Tom approved (2026-11-29)
that Gwyn installs this user-level packet after Dushich approves.
Backlog item R02 of [`../../ROSE_AUTONOMY_BACKLOG.md`](../../ROSE_AUTONOMY_BACKLOG.md).

## What changes

Rose's chatbot stops keeping input in an 8-item memory queue and commits
every input to a SQLite inbox before working on it (`inbox.py`). Details
and behaviour: [`../../chatbot/README.md`](../../chatbot/README.md),
section "Durable inbox". Visible differences for Tom:

- An input interrupted by a restart is answered again after the restart,
  with a warning to Rose to check before repeating physical actions.
- Input text is stored on Syra's disk (`~/.local/state/rose-chat/inbox.db`,
  0600). Closed items are deleted after 7 days.
- **Stop** in the GUI discards queued human input (as before) but records it.
- Nothing else: same tools, same voice, same "love" trigger, same GUI.

The shared autonomy daemon and `rose/autonomy/` are **not** part of this
packet; Syra has no sense lines yet (R04).

## Files

All in `/noobia/rose_tools/chatbot/` on Syra (her compatibility layout),
owner `rose:rose`, mode 0664 like the files beside them.

| Source (repo) | SHA-256 new | Replaces (SHA-256 on Syra now) |
|---|---|---|
| `rose/chatbot/inbox.py` | `4a4900e636166a40e8377064050e499c72441f91e0ba427a57f0647946933c76` | new file |
| `rose/chatbot/server.py` | `201077ce84a3d666379093cb04c1ba0e31f0bc60a21ed5bd02ef5047903d8a23` | `4c8a3e5ea6154e217669832a607cf4543b6fc20804df1ed3d020940ff259031b` |
| `rose/chatbot/core.py` | `aa9aafb83831a3510e8b92d1b147192573b9a4d0429c609a373cb8c00c33b8e9` | `6bad221d243fe7eb05f790def1e5e39d89aedcdaf6fe07c5da88d060ff3ac9dc` |
| `rose/chatbot/README.md` | `41727622ccfcf109a33b8e4db53270e3ede366b02672a07c6ef59e7d0df8ce7d` | `26dc6497650f28cf85f168b507677465bf4870738c0c6cabdfbda2df23b13917` |
| `rose/chatbot/test_inbox.py` | `2235dd0a908c82e74c7323e24d93009f147a1a307008dfff8386dde8989aecba` | new file |

Backups: `server.py.pre-r02`, `core.py.pre-r02`, `README.md.pre-r02`
(must not exist before install).

## Commands (from `/noobia` on Nexus)

```sh
rose/install/r02-inbox/packet.sh preflight   # read-only; run 2026-11-29 by Gwyn: PASS
rose/install/r02-inbox/packet.sh install     # preflight again, stage, test staged copies, swap, restart rose-chat
rose/install/r02-inbox/packet.sh verify      # hashes, service, file modes, inbox_status
rose/install/r02-inbox/packet.sh rollback    # restore pre-r02 files, remove inbox.py, restart
```

`install` uploads to hidden staged files, checks their hashes, makes the
backups, runs `test_inbox` + `test_chat` (35 tests) on Syra against the
staged copies in a temporary copy of her layout (`chatbot/`, `calls/`,
`shell/`); if they fail it removes the backups and stops with nothing changed; then moves the files into place
and restarts only the user service `rose-chat.service`. No sudo, no
system unit, no reboot.

## Expected output

- preflight: `sources: 5 files match`, `active`, `python ok, sqlite 3.46.1`,
  `syra: old hashes match, no backups or inbox yet, rose-chat active`.
- install: `Ran 35 tests`, `OK`; then `active`, `installed`.
- verify: `active`; `700 .../rose-chat`, `600 .../inbox.db`;
  `inbox_status {"counts": {}, "open": 0, "autonomy_paused": false, "busy": false}`.
- Then one human turn (keyboard on the touchscreen, or `rose-chat.sock`
  with source `keyboard`): Rose answers once, aloud through HDMI audio;
  `inbox_status` shows `{"acked": 1}`.

## Disable and rollback

- Autonomy pause (not needed yet): `touch ~/.config/rose-chat/autonomy.disable`
  on Syra; human input is still answered.
- Full rollback: `packet.sh rollback` (checks the backup hashes first).
  The inbox file stays; delete `~/.local/state/rose-chat/` by hand if wanted.

## Attendance

None required: no physical actuation beyond one spoken reply during verify.
Restarting `rose-chat` drops the 8-turn conversation context in RAM (as any
restart does). The GUI reconnects by itself within a second.

## Risks

- The GUI imports `server.py`; it keeps its loaded copy until its next
  restart, and the new module only adds an import of `inbox.py`.
- If SQLite fails to open the inbox (disk full, permissions), `rose-chat`
  fails to start: rollback restores the old files.

## Reviews

| Reviewer | Date | Verdict |
|---|---|---|
| Dushich | 2026-11-29 | CHANGES NEEDED (F1-F8, [review](REVIEW-dushich-1.md)), then APPROVE ([re-review](../REVIEW-dushich-2.md)) |
