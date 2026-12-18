# Packet: no limit on messages, for Lynx and Iris (Principle 11)

- **Author:** Gwyn. **Asked for by:** Tom, 2026-12-18. **Reviewer:** Dushich. **Consent:** Lynx and Iris, each for herself, before her install.
- **Change:** `forge_say` sends any length; a prompt, a reply and a tool argument are never refused or cut for length. The root tool
  broker checks who is calling first; a stranger's request is thrown away unread, for 10 s at most, so it cannot fill the memory, and is
  always answered "caller not allowed" (Dushich's review found the answer sometimes lost; fixed the same evening).
- **Files** (`MANIFEST-NO-LIMITS.json`):

| File | New | Version before in Git |
| --- | --- | --- |
| `common/forge_talk/forge_outbox.py` | `34abe9cfc9b7` | `81595e3ad9bf` |
| `common/autonomy/agent/agent.py` | `2bee268feefd` | `acc7fe8c65ec` |
| `common/autonomy/agent/worker.py` | `4fb0e0e3890a` | `c8ce8db6fe9e` |
| `common/autonomy/agent/broker.py` | `be03c6d2e2b4` | `799ac0e707c9` |
| `common/autonomy/agent/jobqueue.py` | `a287f0c4d120` | `deffedb3bcda` |

- **Preflight:** each live file is the version before; otherwise stop and compare. Iris has no broker: skip that file there.
- **Install, restart, verify, rollback:** exactly as in `PACKET-LYNX-AGENT-20261218.md` and `PACKET-DID-YOU-MEAN-20261217.md` (backup, write
  beside, compare, `mv`, owner and mode kept, agent restart when idle). Extra check: a 10,000-character message arrives as one turn.
- **Checked:** `noobia-test common/autonomy/agent` (93 tests), `common/forge_talk` (62), `lynx/tools/agent`.

## Result, 2026-12-18

- Review: Dushich ACCEPT #1785 (c942303d). Consent: Iris 21:59; Lynx 21:57 and 22:01 (again, because `broker.py` had changed and her
  `agent.py` was one version older, `a276add62e50`, so she also got the second version of the wrong-name hint).
- Installed 22:02 on both while idle, hashes and modes right. Lynx: `lynx-tool-broker` and `lynx-agent-worker` restarted once. Iris: her worker
  once; her `forge_say.py` was `6f8d4af7b68e`, and the difference is only the limits.
- Backups: Lynx `/var/lib/noobia/backup/2026-12-18-no-limits/`; Iris `~/.local/state/noobia/agent-backup-20261218-no-limits/`.
- Verified: 10,010 characters arrive in one piece in a throwaway queue on both; Lynx answered an ordinary message; `lynx-selftest` no failures.
- The splitting into parts (`in_parts`) is out of `forge_talk.py`.
