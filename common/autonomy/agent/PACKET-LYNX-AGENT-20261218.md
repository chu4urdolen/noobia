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

### Added for Lynx's conditions (2026-12-18)

Her yes depends on two things: the new list must be visible to her, and she must know where the old files are kept.

| Source | On Lynx | Mode | Now | New SHA-256 |
| --- | --- | --- | --- | --- |
| `common/autonomy/tools/my_tool_calls.py` | `/var/lib/noobia/tools/my_tool_calls.py` | 0755 | new | `e411fc582fc703008c3f80f2f3389a1889d2ae3d53c3069f174c0128a430f1ec` |
| `lynx/tools/local_calls/lynx_agent_health.sh` | `/usr/local/share/lynx/agent-tools/lynx_agent_health.sh` | 0755 | `3376c510fbf0…` | `a5cbab7f19c1033932be7d0612f7e9c76ca65d1cc63536c4a576a40cb79ce28d` |

- `my_tool_calls`: her own list, newest first, read-only. `lynx_agent_health`: a short summary and the tool's name.
- `lynx_queue_health` is **not** changed: `lynx-noobd` accepts exactly four fields there (`queue_health_v1`).
- **Privacy fix:** the worker's umask is 0022 and `/var/lib/lynx-agent` is 0755, so the ledger would be readable by every
  account on her phone. The install creates it empty with mode 0600 first; SQLite gives its side files the same mode.

## Rehearsed 2026-12-18 on a copy of her real installed files (Python 3.14)

- Agent, worker, replay and broker tests with the five files laid over her copy: 87 of 87 pass.
- A whole job (real worker and agent processes, stub model, an event table of her shape with 12 275 rows): answered,
  event `acked`, the `attempts` column added, one ledger row, nothing replayed. The same model reply gives
  `secret</think>Hello…` from her present agent and `Hello…` from the new one.
- **Rollback:** her present code runs a whole job on an event table the new code has already changed.
- On Lynx, 13:05 (read-only): no event is in state `delivered`, so nothing old will be replayed at the start.

## Preflight

The three live hashes are as above, `lynx_agent_health.sh` is `3376c510fbf0…`, and the ledger file does not exist; `action_ledger.py` and `replay.py` do not exist; no `*.running` or `*.pending` job;
still no `delivered` events; start-up has finished (`rc-status`).

## Install

1. `cp -p` the four live files, and a SQLite online backup of `/var/lib/noobia/autonomy/events.db`, to
   `/var/lib/noobia/backup/2026-12-18-agent/`.
2. Write each file beside its target as `.new`; check its hash; mode 0644; `py_compile` to a throwaway file.
3. Create the empty `/var/lib/lynx-agent/action_ledger.sqlite3`, root, mode 0600 (it must not exist before).
4. `mv` in this order: `my_tool_calls.py`, `lynx_agent_health.sh`, `action_ledger.py`, `replay.py`, `events.py`, `agent.py`, `worker.py`.
5. With no job running: `rc-service lynx-agent-worker restart`. Nothing else is restarted.

## Verify

Seven hashes and modes; the ledger and its side files are 0600; `my_tool_calls` and `lynx_agent_health` show the list; worker started, no traceback or `replay_pass_failed` in `/var/log/lynx-agent-worker.log`; one
ordinary chat turn is answered; a ledger row exists for each tool it used; `lynx-selftest run` shows no new failure.

## Switches and rollback

- Replay only: `"replay_enabled": false` in noob.json `agent.worker`, then restart the worker.
- Rollback: `cp -p` the four backups back, remove the three new files, restart the worker. The extra column and
  `/var/lib/lynx-agent/action_ledger.sqlite3` do no harm. The event backup is only for a damaged database.

## For later

Her agent runs as root today (`LYNX_AGENT_USER` is commented out in `/etc/conf.d/lynx-agent-worker`). Whoever turns that
on must first give the ledger its own folder owned by `lynx-agent` (`agent.worker.action_ledger`), or every tool call fails.

Until her next boot the running `autonomyd` keeps the old `events.py` in memory and could mark a `gave_up` event as
`delivered` again (Dushich, #1725). No tool runs twice; the event gives up again at once.
If `agent.worker.action_ledger` is ever set to another path, `lynx_agent_health` needs the same path in `LYNX_ACTION_LEDGER`:
it does not read the configuration (Dushich, #1741).

## Result, 2026-12-18

- Reviews: Dushich ACCEPT #1725 (the five agent files) and #1741 (the additions). Consent: Lynx, on two conditions, both met.
- Installed 15:26:35 in a quiet moment, worker restarted once by 15:26:41. All 7 hashes and modes are right, the ledger is 0600.
- Old files and a copy of `events.db`: `/var/lib/noobia/backup/2026-12-18-agent/` on Lynx.
- Verified live: an ordinary chat job ran on the new code; she called `my_tool_calls` herself at 15:27:14 and it worked;
  `lynx_agent_health` finds the list. `lynx-selftest`: no failures, one known warning (`power-thermal-guard.disable`).
