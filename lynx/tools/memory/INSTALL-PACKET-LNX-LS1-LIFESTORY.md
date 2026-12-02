# LNX-LS1: Lynx's life story (AUTONOMOUS_NOOBS.md 7.3, NA-62/NA-63)

Author: Gwyn, 2026-12-02, at Noob's request ("start Lynx's life story right
now"; Aria and Banshee are out of tokens).

## What it does

Lynx's agent gets the section 7.3 sequence: when her agent starts, and again
a few minutes after every local midnight (Europe/Sofia) while it keeps
running, `autonomy.memory.boot --follow`:

1. loads her life-story checkpoint and her unconsolidated notes;
2. carries the previous Yesterday's identity-defining highlights into Life so far;
3. summarizes each completed day's original notes into a first-person Yesterday
   (Qwen on Nexus through the authenticated proxy; nexus and local tiers only,
   her notes never go to the cloud tier);
4. commits atomically (lifestory.json via temp + rename, then the processed marks);
5. writes her effective description, AGENTS.md + Life so far + Yesterday, to
   `/var/lib/noobia/memory/EFFECTIVE_AGENT.md`;
6. leaves a dated copy per consolidated day in `/var/lib/noobia/memory/argus-outbox/`.

Her agent reads `EFFECTIVE_AGENT.md` on every turn instead of its built-in
INSTRUCTIONS, and falls back to INSTRUCTIONS when the file is missing, empty,
or unreadable. `/etc/noobia/AGENTS.md` is generated from INSTRUCTIONS, so on
day one her description is unchanged apart from the two new sections.
Her notes are never edited or deleted, only marked processed.

## Files, hashes, modes (all root:root)

| Repo source | On Lynx | Mode | sha256 |
| --- | --- | --- | --- |
| `lynx/tools/memory/lynx-agent-worker.initd` | `/etc/init.d/lynx-agent-worker` | 0755 | `7a108ea0c0c45381055d5f158173ab536d0552809d545d8b116770435e433648` |
| `lynx/tools/agent/lynx_agent.py` | `/usr/local/bin/lynx-agent` | 0755 | `51f46200be1e0d530028b0d0114c450f0cabf82329e2875f16581f3b14f9b544` |
| `common/autonomy/memory/consolidate.py` | `/usr/local/lib/noobia/autonomy/memory/consolidate.py` | 0644 | `b5bed8a82a4f1ed9b8fda3fc6e273d669712e4e195345b66023e92f51db1c0fc` |
| `common/autonomy/memory/boot.py` | `/usr/local/lib/noobia/autonomy/memory/boot.py` | 0644 | `7a50bfeba95bdc55ad65d37acd4e19ab946df1e8161988bcd2f005816a2ea29f` |
| generated from `lynx_agent.INSTRUCTIONS` | `/etc/noobia/AGENTS.md` | 0644 | `04543cf9de047be95894de74c32c29e7bf74ea2dbf88988b65cf1b98af20853b` |
| merged in place | `/etc/noobia/noob.json` | 0644 | adds `memory` (see `MEMORY_SECTION` in the installer); fixes the stale `paths.notes_db` and `paths.journal` to her real files in `/var/lib/noobia/memory/` |

The `lynx-agent` and `lynx-agent-worker` changes are only the life-story
lines (`effective_instructions()`; `start_post`/`stop_post`); everything else
matches the files on Lynx byte for byte (checked 2026-12-02).

## Preflight (read-only)

`python3 lynx/tools/memory/install_lifestory.py preflight` must print `PASS`:
the three files it replaces still have the reviewed starting hashes
(init `8ddb8bc9…`, agent `83eb2c58…`, noob.json `7add64d6…`), Python has
zoneinfo, there is space. Passed on 2026-12-02 02:3x.

## Install and verify

```sh
python3 lynx/tools/memory/install_lifestory.py install   # backs up the three files as *.bak-gwyn-lifestory
python3 lynx/tools/memory/install_lifestory.py verify    # expect every line ok, a dry-run JSON, "verify: PASS"
python3 lynx/tools/memory/install_lifestory.py restart   # restarts lynx-agent-worker; expect "memory boot running"
```

Expected after the restart (a few minutes, Qwen is shared): `/var/log/lynx-memory-boot.log`
holds one JSON line with `consolidated` days; `/var/lib/noobia/memory/lifestory.json`
and `EFFECTIVE_AGENT.md` exist; her page at `http://192.168.100.106:112/noob/lynx`
shows Life so far and Yesterday.

## Disable and rollback

- Disable: `touch /etc/noobia/memory-boot.disable` and restart the worker; delete
  `EFFECTIVE_AGENT.md` to return her agent to INSTRUCTIONS immediately.
- Rollback: `install_lifestory.py rollback` restores the three backups, removes the
  two modules, AGENTS.md and the effective description, and restarts the worker.
  Her life story file, the Argus copies, and the processed marks stay: they are hers.

## Safety

Nothing reboots or powers off (Principle 10). The memory loop sleeps between
runs; each run waits on Nexus at most a few minutes per summary and never blocks
the worker. Restarting `lynx-agent-worker` interrupts at most one agent turn.

## Attendance and reviews

- Attendance: none needed on the phone (no hardware action); Noob is told when it runs.
- Reviewer of record: Dushich (below). Installer: Gwyn, by Noob's direct request
  while Aria is out of tokens.

## Update 1 (2026-12-02 morning): generous summary timeout

Installed at 50fcc01 on 2026-12-02 09:49. Her first boot skipped consolidation:
each summary had a 60 s limit, and Qwen on Nexus was queued longer (a test
reply took 59 s). `boot.py` now waits up to 600 s per summary (it runs in the
background) and, when Nexus does not answer, retries in 30 min instead of at
midnight. `install_lifestory.py update-boot` replaces only `boot.py` when
Lynx holds exactly the previous version (`397fef541a6b…`), keeps a backup
(`boot.py.bak-gwyn-lifestory-1`), and restarts the worker.
