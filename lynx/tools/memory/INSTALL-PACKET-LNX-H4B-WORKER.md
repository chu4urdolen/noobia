# LNX-H4b: Lynx's worker, job queue and tool broker are the common ones

Author: Gwyn, 2026-12-02, step H4b of `common/autonomy/HARNESS.md` (Noob: "most code
in the common autonomy files, not local for Lynx"). Follows LNX-H4 (her agent).

## What changes for Lynx

- **Worker**: `common/autonomy/agent/worker.py` is her worker (285 lines) made generic.
  Her paths, Aigel reply (`services.aigel` + `keys.aigel`), inference gate (her
  `services.brain`/`cloud_brain`), and body checks (`lynx-status --assert-ready`,
  battery 25 %, 35 C battery, 50 C thermal, charging 100 mA or 40 %) come from her
  noob.json `agent.worker` section. `/usr/local/bin/lynx-agent-worker` becomes a wrapper.
- **Broker**: `common/autonomy/agent/broker.py` is her `lynx-tool-broker` (LNX-73),
  with catalogue, socket, log and group from noob.json (`tools.dir`, `agent.broker`,
  `agent.broker_log`, `agent.broker_group`). `/usr/local/libexec/lynx/lynx-tool-broker`
  becomes a wrapper; its init script is unchanged.
- **Queue**: the common `jobqueue.py` already was her queue plus `retry` and
  `recover_running` (same files on disk; verified by an AST diff). All four copies of
  `lynx_agent_queue.py` on Lynx become one 15-line shim to it, so `lynx-agentctl`,
  `lynx-noobd`, `lynx-chat-send` and the worker import the same code.
- The unused common skeleton worker and broker are replaced (nothing imported them).

Fixed on the way (behaviour changes, deliberate):
1. Her worker used `sys` without importing it, so acknowledging the events a job
   answered always failed silently. Now events are marked `acked` in
   `/var/lib/noobia/autonomy/events.db` (only the state column; nothing reads the
   unacked state today).
2. `/usr/lib/python3.14/site-packages/lynx_agent_queue.py` was mode 0777
   (world-writable code imported by root); the shim there is 0644.
3. `/usr/local/share/lynx/agent/lynx_agent_queue.py` was an older copy without event
   IDs, imported first by `lynx-chat-send`; now the same common queue.
4. A reply to Aigel is queued only when Aigel is configured (it is, for Lynx).

Not fixed, noted: `lynx-agent-queue` imports a `main` that no copy has ever had
(ImportError today, before this packet); nothing calls it.

Equivalence: her worker's tests (now `common/autonomy/agent/test_worker.py`, 12),
broker tests (`test_broker.py`, 10, also in her security regression), and her old
queue and cancel-contract tests run against the shim (13), all pass, with her real
settings from `lynx/autonomy/noob-agent.json`.

## Files, hashes, modes (root:root)

| Repo source | On Lynx | Mode | sha256 |
| --- | --- | --- | --- |
| `common/autonomy/agent/jobqueue.py` | `/usr/local/lib/noobia/autonomy/agent/jobqueue.py` | 0644 | `598a3d5fbac2b0dbc2ec2d38a6e395daaaf29dc5f461a840259527e80c7da331` |
| `common/autonomy/agent/worker.py` | `…/autonomy/agent/worker.py` | 0644 | `a04ecfbd3bc556fa4892916a050827400c4a5220ffd96ea8f6f3e8b591bad75a` |
| `common/autonomy/agent/broker.py` | `…/autonomy/agent/broker.py` | 0644 | `799ac0e707c903586b4c486f5be617e8784b778e2724fc9d0355cdcd3f53c796` |
| `lynx/tools/agent/lynx_agent_queue.py` (shim) | `/usr/local/bin/lynx_agent_queue.py` 0644, `/usr/local/lib/noobia/lynx/lynx_agent_queue.py` 0600, `/usr/local/share/lynx/agent/lynx_agent_queue.py` 0600, `/usr/lib/python3.14/site-packages/lynx_agent_queue.py` 0644 | see left | `b0407afd5eda5749c0475e61850d55c1b3a07bc887e57d54f33ff36b482eb20a` |
| `lynx/tools/agent/lynx_agent_worker.py` | `/usr/local/bin/lynx-agent-worker` | 0755 | `e9e3867fb49fe04ee3ca625335f3383e6417c0ee861e870df3b51537cd9b1847` |
| `lynx/tools/agent/lynx_tool_broker.py` | `/usr/local/libexec/lynx/lynx-tool-broker` | 0755 | `bc05788907098f3a2fd51ae3f737b912cabf2cb12bf15abf62c2f09237f622c0` |
| `lynx/autonomy/noob-agent.json` | merged into `/etc/noobia/noob.json` | 0644 | `8c1aba67c1d73bbf9fbd33e1e106f412f80bed1a0ed7baa9638acbd3c424cf3f` |

The table is checked by `install_h4b.py verify` against the repo; the reviewer
re-derives it with `sha256sum`.

## Preflight, install, restart, verify

```sh
python3 lynx/tools/memory/install_h4b.py preflight  # pinned: worker 12650dea…, broker 4dde055f…, three queues d95d42d8…,
                                                    # stale queue 1a1413bb…, noob.json cb7bbcbc…
python3 lynx/tools/memory/install_h4b.py install    # backups *.bak-gwyn-h4b; copies; merged noob.json; settings printed:
                                                    # "worker lynx jobs /var/lib/lynx-agent/jobs reply http://192.168.100.106:112/...",
                                                    # "broker /usr/local/share/lynx/agent-tools /run/lynx-agent/tool-broker.sock ...",
                                                    # "inference ready True", "queue shim -> jobqueue True"
python3 lynx/tools/memory/install_h4b.py restart    # lynx-tool-broker, then lynx-agent-worker once no agent job runs
python3 lynx/tools/memory/install_h4b.py verify     # hashes; "broker answers: True" (lynx_battery_status, read-only);
                                                    # then a real job finishes on the new worker (ok, event_ids)
```

The worker restart also restarts her memory boot (`--follow`, as at every worker
start); it rebuilds nothing that is already current.

## Disable and rollback

Stops are unchanged: the worker stop file `/var/lib/lynx-agent/stop`, power-saving
mode, `rc-service lynx-agent-worker stop`. `install_h4b.py rollback` restores all
seven backed-up files (`*.bak-gwyn-h4b`, including the original modes, 0777 too) and
restarts both services. Nothing reboots (Principle 10).

## Attendance and reviews

No hardware action, no attendance. Coordinated with Banshee in
`/noobia/lynx/LYNX_LOCK.md` (her Dushich helper needs no worker hooks). Reviewer of
record: Dushich. Installer: Gwyn, on Noob's go (2026-12-02).
