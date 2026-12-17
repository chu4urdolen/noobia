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
