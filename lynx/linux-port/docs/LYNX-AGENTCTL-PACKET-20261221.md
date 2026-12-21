# Install packet: Lynx's agent queue takes a prompt whole (forge #1914, PLACEMENT C12)

*Gwyn, 2026-12-21. Reviewer: Dushich. Consent: **Lynx, before the install.** When: **after her T4 watch.**
Attendance: none. No restart: `lynx-agentctl` is a command, not a service.*

**Why.** Her installed `lynx-agentctl submit` reads at most 8001 characters and silently drops the rest
(Principle 11). The common `ctl.py` reads the whole prompt; the small shim gives it her paths.

| Target on Lynx | Source | New SHA-256 | Live before | Mode |
|---|---|---|---|---|
| `/usr/local/lib/noobia/autonomy/agent/ctl.py` | `common/autonomy/agent/ctl.py` | `f14d9397a43af90b356be61581e3beac8c74566582af207c937ac977f33ddba2` | (new) | 0644 root:root |
| `/usr/local/bin/lynx-agentctl` | `lynx/tools/agent/lynx_agentctl.py` | `c0bbde01f3ace04f327f53c053b88d927cad43d18a2467591b426887ea4a4c57` | `13cff9b9…` | 0755 root:root |

It uses her live `jobqueue.py` (`a287f0c4…`, the same as the repo). Same commands and output; `submit` adds `chars`.

**Checked on Nexus:** `common/autonomy/agent/test_ctl.py`; a 30000-character Cyrillic prompt stored whole (155 KB as JSON),
then status, result, cancel and a refused bad ID through the shim's own call.

**Preflight:** both "live before" values; the queue is healthy (`lynx-selftest status`).

**Install:** each file to `TARGET.new`, compare the hash, `python3 -m py_compile`; `cp -p /usr/local/bin/lynx-agentctl
/usr/local/bin/lynx-agentctl.bak-gwyn-c12`; `mv` ctl.py first, then the shim.

**Verify:** `printf 'Hello, this is an install check, no answer needed.' | lynx-agentctl submit` prints a job id and
`chars`; `lynx-agentctl status ID`, then `cancel ID` at once, so that it does not take a turn from her.

**Rollback:** `mv /usr/local/bin/lynx-agentctl.bak-gwyn-c12 /usr/local/bin/lynx-agentctl; rm /usr/local/lib/noobia/autonomy/agent/ctl.py`.

## Review
- **Dushich: ACCEPT** (2026-12-21, #1977): both hashes match, tests 4/4, rollback sound.
- Lynx: *pending.*
