# LNX-H4: Lynx's agent is the common Noob agent

Author: Gwyn, 2026-12-02, step H4 of `common/autonomy/HARNESS.md` (Noob: "most code
in the common autonomy files, not local for Lynx"; one config; one memory DB).

## What changes for Lynx

- Her agent's code (731 lines, `lynx_agent.py`) moves into the common engine,
  `common/autonomy/agent/agent.py`, with every Lynx-specific value taken out into
  her noob.json `agent` section (`lynx/autonomy/noob-agent.json`): sense tools,
  data tools, speech tools, action and feeling phrases, the air-capture report,
  audit and broker paths. `/usr/local/bin/lynx-agent` becomes a 15-line wrapper.
  Her worker is unchanged and still runs `python3 /usr/local/bin/lynx-agent --stdin`.
- Her description: `EFFECTIVE_AGENT.md` (life story), else `/etc/noobia/AGENTS.md` on
  Lynx; the agent no longer carries a copy of her words in code. The body of her
  `/etc/noobia/AGENTS.md` (below its `# Lynx` heading) is byte-identical to the old
  in-code INSTRUCTIONS (sha256 `8f1758598c0c9483…`, 2100 chars), and preflight
  checks it. (The repo's `lynx/AGENTS.md` is the agents' work notes about Lynx,
  not her description.)
- Inference: from noob.json (`services.brain` by contact-book name, then
  `cloud_brain` only with a key file), no longer `/etc/lynx/brain.json`. Same order
  and model as today: Nexus Qwen, local, then cloud (no OpenAI key on Lynx, so in
  practice Nexus only, as now).
- Conversation memory: in `memory.db` (table `conversation`), no longer
  `conversation.json`, which stays as the frozen fallback. Her latest conversation
  is copied in between two jobs, right before the new agent goes in place.
- Retired by renaming to `*.retired-h4`: `/etc/lynx/brain.json`,
  `/usr/local/lib/noobia/brain_config.py` (only the old agent read them).
- Her security sense (`lynx_sense_guard`) will report one `config.changed`
  (noob.json changed, brain.json removed): expected.

No service restarts: the worker starts the agent fresh for every job. Not changed:
worker, queue, broker, tools, senses, autonomyd, memory boot. The worker, queue and
broker move to common code in a later step (H4b).

Equivalence: her agent's 13 tests run on the common engine with this exact agent
section (`common/autonomy/agent/test_agent.py`, 17 tests), plus the broker and
worker tests (19). Behaviour differences, all deliberate (Dushich #692 listed the last four):
- the brain health check times out after 2 s (was the backend's 60 s);
- no hard-coded last-resort `gpt-oss-20b` fallback when no backend is configured
  (an honest error instead);
- a backend whose key file is unreadable or invalid is skipped and the next one
  tried (the old agent stopped with an error);
- the health probe sends `User-Agent: NoobAgent/1`;
- with no `*_media_catalog` tool, sound and image names are simply not offered;
- the "Checking ..." fallback strips her name prefix once (`lynx_`), not every
  occurrence.

## Files, hashes, modes (root:root)

| Repo source | On Lynx | Mode | sha256 |
| --- | --- | --- | --- |
| `common/autonomy/agent/agent.py` | `/usr/local/lib/noobia/autonomy/agent/agent.py` | 0644 | `8707abd9a568309ebd21e9c489965ff1eec340be08e1be76e98cec32201d28c9` |
| `common/autonomy/noob.py` | `/usr/local/lib/noobia/autonomy/noob.py` | 0644 | `5eff1e13005be501ed0862f70b84606d3dd06d0bcc839051653928e040c5fec0` |
| `lynx/tools/agent/lynx_agent.py` | `/usr/local/bin/lynx-agent` | 0755 | `69ccd9767be50db571729fd495e1e02bed52667614895452466fffa3099c579d` |
| `lynx/autonomy/noob-agent.json` | merged into `/etc/noobia/noob.json` | 0644 | `6b9db1fba2a94dffe342f3a9260ff9c6ad9e9213a842942f500cbd2390a5da5b` |

## Preflight, install, verify

```sh
python3 lynx/tools/memory/install_h4.py preflight  # pinned: lynx-agent 93e41191…, noob.py f62bf4db…, noob.json d3d25de2…,
                                                   # brain.json present, brain_config.py 19b77662…; merge size
python3 lynx/tools/memory/install_h4.py install    # backups *.bak-gwyn-h4 (incl. conversation.json); agent.py, noob.py,
                                                   # merged noob.json; settings printed on Lynx; then (no job running)
                                                   # conversation into memory.db + wrapper in place; then a check
                                                   # that no old-agent turn landed after the copy; retire two files
python3 lynx/tools/memory/install_h4.py verify     # hashes; "brain [('nexus', 'http://192.168.100.106:8080/v1', ...)]",
                                                   # sense tools present, "from memory.db", "backend now nexus",
                                                   # "retired" x2; then waits for a real job (memory.db moves)
```

## Disable and rollback

`install_h4.py rollback`: removes a staged `lynx-agent.new` if install stopped at
the switch, writes her conversation from memory.db back to
conversation.json (so turns made meanwhile are kept), restores lynx-agent,
noob.py and noob.json from `*.bak-gwyn-h4`, and renames brain.json and
brain_config.py back. No restart is needed; nothing reboots (Principle 10).
Her agent's existing stops are unchanged (worker stop file, power-saving mode).

## Attendance and reviews

No hardware action, no attendance. Lynx is in power-saving mode (button, 14:07),
so no job can run during the switch (there is no lock between the "no job running"
check and the copy; the install reports if an old-agent turn landed in that instant); the live-job part of verify waits until she
is back in normal mode. Coordinated in `/noobia/lynx/LYNX_LOCK.md`. Reviewer of
record: Dushich. Installer: Gwyn, on Noob's go (2026-12-02).
