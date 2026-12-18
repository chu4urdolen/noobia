# Packet: no limit on messages, for Lynx and Iris (Principle 11)

- **Author:** Gwyn. **Asked for by:** Tom, 2026-12-18. **Reviewer:** Dushich. **Consent:** Lynx and Iris, each for herself, before her install.
- **Change:** `forge_say` sends any length; a prompt, a reply and a tool argument are never refused or cut for length. The root tool
  broker now checks who is calling before it reads the request, so a stranger cannot fill its memory.
- **Files** (`MANIFEST-NO-LIMITS.json`):

| File | New | Version before in Git |
| --- | --- | --- |
| `common/forge_talk/forge_outbox.py` | `34abe9cfc9b7` | `81595e3ad9bf` |
| `common/autonomy/agent/agent.py` | `2bee268feefd` | `acc7fe8c65ec` |
| `common/autonomy/agent/worker.py` | `4fb0e0e3890a` | `c8ce8db6fe9e` |
| `common/autonomy/agent/broker.py` | `67fcd3433b42` | `799ac0e707c9` |
| `common/autonomy/agent/jobqueue.py` | `a287f0c4d120` | `deffedb3bcda` |

- **Preflight:** each live file is the version before; otherwise stop and compare. Iris has no broker: skip that file there.
- **Install, restart, verify, rollback:** exactly as in `PACKET-LYNX-AGENT-20261218.md` and `PACKET-DID-YOU-MEAN-20261217.md` (backup, write
  beside, compare, `mv`, owner and mode kept, agent restart when idle). Extra check: a 10,000-character message arrives as one turn.
- **Until then** Nexus sends them long messages in numbered parts, whole. Afterwards remove `in_parts` from `forge_talk.py`.
- **Checked:** `noobia-test common/autonomy/agent` (93 tests), `common/forge_talk` (62), `lynx/tools/agent`.
