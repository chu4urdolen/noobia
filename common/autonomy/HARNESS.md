# One harness for every Noob: review of Lynx and the plan (2026-12-02)

Noob's goal: autonomy and continuity work the same way on every Noob, from
common code, configured by at most **one JSON file** that reuses the contact
book, with continuity in **one database** on the Noob's own machine.

Reviewed by Gwyn on Lynx (live) and in `/noobia`, 2026-12-02.

## What Lynx runs today

**Configuration: five sources that overlap.**

| File on Lynx | Read by | Holds |
| --- | --- | --- |
| `/etc/noobia/noob.json` (profile) | `profile.py` (only the unused common agent), memory boot | name, timezone, paths, senses, a `window` that duplicates `trigger`, brain names, memory |
| `/etc/noobia/autonomy.json` | `autonomyd` (live), Senses manager | host, log view, Aigel URL with Nexus's IP, adapter, ranker, prioritizer, trigger, harness |
| `/etc/lynx/brain.json` | Lynx's own `brain_config.py`, memory boot | inference backends with Nexus's IP |
| `/etc/noobia/event_priorities.json` | `config.py`, sensekit, Lynx's senses | event priorities |
| repo `common/autonomy/config/lynx.json` | `config.py`, Senses manager | a copy of autonomy.json that has drifted from Lynx's |

Plus `route.py`'s built-in defaults, a third inference format with Nexus's IP in
code, and Nexus's address in `lynx-noobd`'s arguments.

**Continuity: five stores.** `memory/notes.db`, `memory/lifestory.json`,
`memory/JOURNAL.md`, the agent's `/var/lib/lynx-agent/memory/conversation.json`,
and a dead second `events/events.db` (1 event, 2026-11-27) beside the live
`autonomy/events.db`.

**Agent: Lynx-only.** `lynx_agent.py`, `lynx_agent_worker.py`, and
`lynx_tool_broker.py` (~1,500 lines) run on Lynx, while
`common/autonomy/agent/` holds universal versions (agent, worker, broker,
jobqueue) that nothing runs.

**Common already and live:** `autonomyd`, `harness`, `trigger`, `ranker`,
`prioritizer`, `views`, `sense`, `events`, `aigel_client`, `memory/boot`.

## The target

1. **One config per Noob: `/etc/noobia/noob.json`, version 2.**

   ```json
   {
     "version": 2,
     "name": "lynx",
     "timezone": "Europe/Sofia",
     "home": "/var/lib/noobia",
     "agents_md": "/etc/noobia/AGENTS.md",
     "services": {
       "brain":  ["Nexus:8080/v1", "local:11434/v1"],
       "aigel":  "Nexus:112",
       "detect": "Nexus:5050",
       "hear":   "Nexus:5052"
     },
     "keys": {"brain": "/etc/lynx/nexus-inference.key", "aigel": "/etc/noobia/aigel-lynx.secret"},
     "mcp": {},
     "logs": {"view": "/var/log/lynx/messages"},
     "autonomy": {"trigger": {}, "harness": {}, "ranker": {}, "prioritizer": {}},
     "senses": ["motion", "touch", "..."],
     "tools": {"dir": "/usr/local/share/lynx/agent-tools"}
   }
   ```

   Services name a contact-book machine (`Nexus`) or `local`, never an IP.
   The contact book ships with the common code, so an address changes in one
   place for every Noob. Defaults fill everything else; `autonomy.json`,
   `brain.json`, and the profile fold into this file.

2. **One continuity database per Noob: `<home>/memory/memory.db`** with
   `notes` (+ full-text search), `life_story` (checkpoint and history),
   `journal` (entries, with Argus's collection marks), and `conversation`
   (the agent's short-term memory). The memory tools, memory boot, the agent,
   and the Nexus page all read it.

3. **One loader: `common/autonomy/noob.py`.** `Noob.load()` returns the
   config with defaults, resolved service URLs, keys, the brain (private tiers
   for memory), the memory database, and the autonomy section, so autonomyd,
   the agent, memory boot, and senses never parse files themselves. It also
   reads today's five files, so nothing breaks during the move.

4. **Lynx runs the common agent stack** (`common/autonomy/agent/`) with her
   personality and tools as data, not her own copies.

## How we get there (each device step is a reviewed packet)

| Step | Where | What |
| --- | --- | --- |
| H1 | Nexus | **done 2026-12-02**: `noob.py` loader (+ `contacts.py`, the one contact-book parser, now shipped with autonomy) and `memory/store.py` (one memory DB, migration from the four stores); Lynx's real configs round-trip to her live autonomy.json with zero differences; a rehearsal migration of copies of her memory matched exactly (24 notes, 12 consolidated, 4 life-story days, journal, conversation) |
| H2 | Lynx | **done 2026-12-02 11:27** (packet LNX-H2, Dushich #688): loader + contact book on Lynx; `noob.json` v2 written from her files (`noob.json.v1` kept); memory.db holds her 28 notes, life story, journal, conversation; lynx-note and memory boot on memory.db (her first note after the switch landed there); old files frozen as fallback |
| H3 | Lynx | **done 2026-12-02 ~13:00** autonomyd and the Senses manager read `noob.json` v2; retire `autonomy.json`, the dead `events/` store, and the repo's `lynx/autonomy/autonomy.lynx.json` (packet LNX-H3). `common/autonomy/config/lynx.json` stays only as the Senses manager's offline mirror, refreshed from Lynx on every read |
| H4a | Lynx | **done 2026-12-02 ~15:45** her agent is the common engine `common/autonomy/agent/agent.py`; her words and body vocabulary in noob.json (`lynx/autonomy/noob-agent.json`); conversation in memory.db; retire `brain.json` and `brain_config.py` (packet LNX-H4) |
| H4b | Lynx | **installed 2026-12-02 ~16:20** (worker restarts with her power mode) her worker, job queue, and tool broker are the common ones (`common/autonomy/agent/worker.py`, `jobqueue.py`, `broker.py`); her settings in noob.json `agent.worker`; all four `lynx_agent_queue.py` copies become one shim (packet LNX-H4b) |
| H5 | any Noob | a new Noob = one `noob.json` + `common/autonomy` |

Banshee is working on Lynx's spectrum analyzer in parallel; we coordinate in
`/noobia/lynx/LYNX_LOCK.md` before each device step.
