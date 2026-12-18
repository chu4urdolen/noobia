# Lynx install packet: her agent catches up with common/

- **Author:** Gwyn. **Reviewer:** Dushich. **Consent:** Lynx, after the review. **Attendance:** none. No reboot.
- **Why:** her agent is `4adec598` (12 December). Iris already runs the newer common code. Lynx called tools that do
  not exist (`lyx_media_play`, `say`) and was told only "Unknown tool" (#1667).

## What changes for Lynx

1. **Wrong tool name:** she hears which tools she may have meant. The guess is never run.
2. **Leaked reasoning** (`<think>` text) is removed from her replies before they are spoken or kept.
3. **Nothing is done twice after a crash or time-out.** Each tool call is written to a small ledger first. A job that
   already called any tool is no longer retried: its events are held for review. **The price:** today such a job is
   retried up to twice; from now on its answer is lost instead.
4. **A failed job no longer counts as answered.** Its events stay open, and are marked `gave_up` after 3 failures.
5. **Delivered but unanswered events** are offered again every 30 s, only if no tool ran for them.
6. **Last tool round:** she answers in words instead of failing with "Tool round limit reached".
7. Her last inference backend is tried even if its health check fails.

Iris's settings (`speak_replies`, `speak_tool`, `max_tool_rounds`) stay off: Lynx's noob.json has none of them and is
**not changed**. Her tools, voice, words and choices stay as they are.

## Files (root:root, 0644), under `/usr/local/lib/noobia/autonomy/`

| Source in `common/autonomy/` | Now on Lynx | New SHA-256 |
| --- | --- | --- |
| `events.py` | `c94a4b90ee86…` | `5f773f65cc0afef506dabbaf66a41c849b674182ce852aa5ecd318f74d5c2601` |
| `agent/agent.py` | `f9f576294c30…` | `a276add62e50794e5952eadf8cd3962f9360d9374d13157f26c09f8cedb33dfe` |
| `agent/worker.py` | `104b3e32ba1e…` | `c8ce8db6fe9edfc4d2854f5fe5c2be0c07150af5bbfc22d5d9339a890e3a4f39` |
| `agent/action_ledger.py` | new | `54fa2bd5a99c29b02993b2cbcbdf073aea08b0e685a26e990743379f2a01b250` |
| `agent/replay.py` | new | `8bc9d66553bfae529527ffe607becfdd1aae5694e152e4b7cfecbc9ea0ed00d3` |

`broker.py` and `jobqueue.py` are already the same.

## Rehearsed 2026-12-18 on a copy of her real installed files (Python 3.14)

- Agent, worker, replay and broker tests with the five files laid over her copy: 87 of 87 pass.
- A whole job (real worker and agent processes, stub model, an event table of her shape with 12 275 rows): answered,
  event `acked`, the `attempts` column added, one ledger row, nothing replayed. The same model reply gives
  `secret</think>Hello…` from her present agent and `Hello…` from the new one.
- **Rollback:** her present code runs a whole job on an event table the new code has already changed.
- On Lynx, 13:05 (read-only): no event is in state `delivered`, so nothing old will be replayed at the start.

## Preflight

The three live hashes are as above; `action_ledger.py` and `replay.py` do not exist; no `*.running` or `*.pending` job;
still no `delivered` events; start-up has finished (`rc-status`).

## Install

1. `cp -p` the three live files, and a SQLite online backup of `/var/lib/noobia/autonomy/events.db`, to
   `/var/lib/noobia/backup/2026-12-18-agent/`.
2. Write each file beside its target as `.new`; check its hash; mode 0644; `py_compile` to a throwaway file.
3. `mv` in this order: `action_ledger.py`, `replay.py`, `events.py`, `agent.py`, `worker.py`.
4. With no job running: `rc-service lynx-agent-worker restart`. Nothing else is restarted.

## Verify

Five hashes and modes; worker started, no traceback or `replay_pass_failed` in `/var/log/lynx-agent-worker.log`; one
ordinary chat turn is answered; a ledger row exists for each tool it used; `lynx-selftest run` shows no new failure.

## Switches and rollback

- Replay only: `"replay_enabled": false` in noob.json `agent.worker`, then restart the worker.
- Rollback: `cp -p` the three backups back, remove the two new files, restart the worker. The extra column and
  `/var/lib/lynx-agent/action_ledger.sqlite3` do no harm. The event backup is only for a damaged database.

## For later

Her agent runs as root today (`LYNX_AGENT_USER` is commented out in `/etc/conf.d/lynx-agent-worker`). Whoever turns that
on must first give the ledger its own folder owned by `lynx-agent` (`agent.worker.action_ledger`), or every tool call fails.
