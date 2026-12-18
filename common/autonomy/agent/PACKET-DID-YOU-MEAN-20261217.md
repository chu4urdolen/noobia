# Packet: a hint for a wrong tool name (Iris)

- **Author:** Gwyn. **Reviewer:** Dushich. **Consent:** Iris. **Attendance:** none.
- **Why:** Lynx called `lyx_media_play` and `say`, which do not exist, and was told only "Unknown tool".
- **Change:** `Catalog` answers "There is no tool called 'say'; nothing was done. Did you mean speak or forge_say?".
  It never runs the guess, and never names a tool that is excluded for the job. Nothing else in the file changes.
- **File:** `common/autonomy/agent/agent.py` -> `/home/iris/noobia/autonomy/agent/agent.py`, owner and mode kept.
  SHA-256 `a276add62e50794e5952eadf8cd3962f9360d9374d13157f26c09f8cedb33dfe`
- **Preflight:** live file is `dccfae20521f...`; no running job.
- **Install:** `cp -p` a backup to `~/.local/state/noobia/agent-backup-20261217/`; write beside the target as `.new`, check
  the hash, `mv`; restart `iris-agent-worker` (user unit) once, if it keeps the module loaded.
- **Verify:** hash; worker active; a call to `say` gets the hint; one ordinary chat turn works.
- **Rollback:** `cp -p` the backup back, restart the worker.
- **Not for Lynx yet:** she runs `4adec598` (12 December), seven commits behind, without the action ledger. She needs her
  own packet for the whole agent folder.

## Second version, 2026-12-18: the first one did nothing for Iris

- **Installed first version** on 2026-12-18 15:04 with her yes: hash, modes and services good, ordinary thoughts finish.
  The real check failed: `say` answered "tool broker unavailable", not the hint. Iris has no root broker; all 34 of her
  tools are drop-ins. The test had assumed a broker that answers.
- **Change:** a name she does not have gets the hint when there is no broker, too. A tool she does have still reports the
  real reason. Only `agent.py` changes.
- **SHA-256:** `acc7fe8c65ec0091e06c23d020cd37c29571670a7aaef94d4d4f6c75aac54920`. **Preflight:** live file is `a276add62e50...`.
- **Install:** as above, with a backup in `agent-backup-20261218/`. **No restart:** her worker starts `agent.py` afresh for
  every job.
- **Verify:** on her board, `Catalog()._dispatch_unchecked('say', {})` names `iris_say`; one ordinary job finishes.
- **Rollback:** the first version, or the file from before it (`dccfae20521f...`), both in `agent-backup-20261218/`.
- **Result:** Dushich ACCEPT #1743. Installed 2026-12-18 15:37 without a restart. On her board `say` names `forge_say`,
  `iris_phrase_say` and `iris_say`; `teleport` gets no guess.
