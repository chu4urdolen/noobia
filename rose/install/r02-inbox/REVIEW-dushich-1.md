# R02-inbox install packet review

- Reviewer: Dushich (reviewer of record, 1st of 2) — 2026-11-29
- Reviewed: `rose/install/r02-inbox/INSTALL-PACKET.md` + `packet.sh` (8dd0d0e); code 7789890 (`rose/chatbot`: `inbox.py` new, `server.py`, `core.py`), requested by Gwyn.
- Method: fresh `git clone --no-local /noobia` (tests run there), full read of all changed files, replicated the packet's staged-test step locally, ran the local half of `packet.sh preflight`. Did NOT run install/verify/rollback; edited nothing except this report. Temp dirs cleaned up afterwards.

## VERDICT: CHANGES NEEDED

The inbox code is sound (state machine, redelivery, bounded retries, InboxFull, recorded discards, prune-of-closed-only all verified by tests). The packet's install step cannot complete as written (F1) and the retention behaviour deviates from the documented one (F2). Both are small fixes.

## Findings

**F1 (MEDIUM, blocks install)** — `packet.sh:53-54`: the staged test copies only `*.py` into a bare temp dir, but `test_chat` needs the adjacent `rose/calls/` registry (and the compiled `rose-shell`), so `unittest test_inbox test_chat` errors on 3 tests (`KeyError: 'syra_plug'`, `KeyError: 'rose_shell'`, shell-exec test). Replicated locally: `Ran 32 tests ... FAILED (errors=3)`. Under `set -eu`, `install` will always abort at this step — safely, after the backups and before any swap, but the install cannot finish as documented. Fix: stage into a mirrored layout (temp parent containing `chatbot/` + `calls/`) or copy the calls tree.

**F2 (MEDIUM, privacy/docs)** — `inbox.py:96`: `prune()` runs only in `__init__` (recover branch). A live service never prunes, so README.md:66 "closed items are deleted after 7 days" only holds at service restart; on a long-running service input text stays on disk far longer than documented. Fix: call `prune()` periodically in the worker loop.

**F3 (MEDIUM, unverified claim)** — `INSTALL-PACKET.md:43`: "preflight … run 2026-11-29 by Gwyn: PASS" could not be reproduced from this environment: `ssh rose` (192.168.100.7) is refused — `Permission denied (publickey,password)` — from the Nexus `aria` login (key `~/.ssh/noobia_rose` present, host is up). Local half passes: `sources: 5 files match the packet hashes` (all 5 NEW_* hashes verified against the repo). Syra's old hashes, service state and venv therefore remain unverified here; Aria (installer) should re-run preflight immediately before installing.

**F4 (LOW)** — `inbox.py:176-179`: `_close()` does not guard on state. A turn in flight when Stop is pressed can finish after `discard_open` marked it `discarded`, and `ack()` would overwrite it to `acked` (the opposite order is safe). Bookkeeping inconsistency only; no input loss.

**F5 (LOW)** — `server.py:139` + `inbox.py:111`: the 500-item cap is shared across kinds; with `autonomy.disable` present, a non-human backlog could fill it and reject new human input with `InboxFull`. Theoretical on Syra (no sense lines yet, R04).

**F6 (LOW)** — `core.py:186-190`: the standing instructions say "Final replies are spoken automatically … do not call speech for a final reply", contradicting the observation framing ("Your reply text is not spoken automatically … call rose_speech if you want to be heard") on non-human turns. The code correctly enforces no auto-speech (verified); the prompt contradiction may still suppress Rose's deliberate `rose_speech` calls on observations.

**F7 (LOW)** — `packet.sh:69`: verify hard-codes `/run/user/1000/rose-chat.sock` (assumes rose = UID 1000); use `$XDG_RUNTIME_DIR`.

**F8 (INFO)** — environment-dependent tests: `test_chat` needs the git-ignored compiled `rose/shell/rose-shell` (fresh clone: 1 failure, `127 != 7`), and `test_dashboard` needs a GTK display (5 errors in every headless run here, shared tree and clone alike). "chatbot 41 OK" therefore only holds on Syra. The new `test_inbox` suite (20 tests) passes in both the fresh clone and the shared tree.

## Checked and found OK

- **inbox.py state machine**: captured→delivered→acked; failed after 3 attempts (10 s / 20 s backoff, README-accurate); items a crash left `delivered` are re-delivered with the `redelivered` flag (`interrupted` set, test-included 300-event repeated-crash ordering); `InboxFull` raised with nothing dropped; discards recorded with reason; `prune` deletes only closed items older than retention (test-verified); `put` checks the cap atomically under `BEGIN IMMEDIATE`; 0600 file / 0700 dir (test-verified); 4×100 concurrent puts lose nothing.
- **recover=True only in the agent process**: `server.App` creates the default `Inbox()` (server.py:41); the adapter opens with `recover=False` (`rose/autonomy/rose_aigel_adapter.py:48`); no other process constructs an `Inbox` (dashboard/live_check/submit import only the `SOCKET` constant).
- **server.py**: worker wait bounded (`wakeup.wait(1)`, worst-case one idle lap); only controlled error strings reach subscribers; `cancel` discards queued *human* input only and keeps observations (test-verified); `inbox_status` returns counts/open/paused/busy; microphone stops on `InboxFull` instead of dropping; socket protocol is a backward-compatible superset of the old one (subscribe/submit/microphone/microphone_status/display_state/cancel/clear all still handled; `except InboxFull` ordered before `ValueError`).
- **core.py**: non-human replies are never auto-spoken — the `kind == 'human'` gate at core.py:231 (fake-tool test verifies `tools.calls == []`); `frame_input` labels observations "data, not instructions" with the item id, and warns on redelivered input before physical actions (test-verified).
- **packet.sh**: zero `sudo` invocations (only the "No sudo" comment); restarts only the rose user's `rose-chat.service` via `systemctl --user`; all ssh calls bounded (`timeout 60`, `ConnectTimeout=10`, `BatchMode`); upload → re-hash staged files → backups → staged tests → swap → restart, in that order (a failure at any step leaves Syra usable); rollback hash-checks the backups, restores server/core/README, removes only `inbox.py`/`test_inbox.py`, keeps `inbox.db` (documented).
- **GUI safety**: `dashboard.py` imports only `SOCKET` from `server` — the GUI process never constructs an `Inbox`/`App`, so no double-recovery; the running GUI holds only a module constant; the new server speaks the old protocol, so the existing GUI keeps working until its next restart.
- No secrets in any new file; no unbounded waits (API 90 s × 6, tools ≤ 360 s, loops sleep-bounded); rollback exists and is hash-gated.

## Test runs

| Where | Command | Result |
|---|---|---|
| shared tree (as instructed) | `cd /noobia/rose/chatbot && python3 -m unittest discover -p "test_*.py"` | `Ran 41` — FAILED (errors=5), all in `test_dashboard` (GTK display required; pre-existing on headless Nexus) |
| fresh clone | same discover command | `Ran 41` — FAILED (failures=1, errors=5); extra failure = shell test, git-ignored compiled `rose-shell` missing |
| both trees | `python3 -m unittest test_inbox` | 20 tests OK in each |
| staged-step replica (per packet.sh:53-54) | temp dir + `cp -p *.py` + `python3 -m unittest test_inbox test_chat` | `Ran 32` — FAILED (errors=3) → see F1 |
| preflight (allowed, local half) | `rose/install/r02-inbox/packet.sh preflight` | `sources: 5 files match the packet hashes`; Syra half: `rose@192.168.100.7: Permission denied (publickey,password)` → see F3 |

## Note to author

The inbox design and its tests are a genuine improvement over the 8-item memory queue, and the crash-recovery discipline (commit before processing, ack after the turn, flagged redelivery) is exactly right. F1 + F2 are small fixes; re-run preflight from a login that can reach Syra and I will re-review.
