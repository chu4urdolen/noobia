# Rose autonomy glue

Rose-side pieces that connect the shared autonomy daemon
(`common/autonomy/autonomyd.py`) to Rose's one agent on Syra. Backlog:
[`../ROSE_AUTONOMY_BACKLOG.md`](../ROSE_AUTONOMY_BACKLOG.md); baseline:
[`../ROSE_R01_BASELINE.md`](../ROSE_R01_BASELINE.md).

```
sense lines (journald, noobia-sense)
  -> autonomyd: view -> events.db -> trigger -> ranker / Aigel
  -> RoseAdapter (rose_aigel_adapter.py)
  -> Rose's durable inbox (../chatbot/inbox.py, kind "sense")
  -> rose-chat's single agent (same queue as keyboard and voice)
```

- `rose_aigel_adapter.py`: `RoseAdapter(agent_link.Adapter)`. Its `_send`
  commits the observation, with evidence and ids, to the inbox. The base class
  gives validation, kill switch, idempotent ids and rate limit. "Delivered"
  means durably stored; the inbox's `acked` state means Rose actually
  processed it.
- Tests: `python3 -m unittest discover -s /noobia/rose/autonomy -p 'test_*.py'`
  (unit tests plus one run of the real shared daemon with a fixture reader).

## Not installed yet

Nothing here runs on Syra. Before it can:

1. Shared fix (Banshee's code): with Aigel disabled, `harness.py` clears
   unmatched chunks instead of delivering them as labelled raw observations
   (R03 requires the latter). `harness._enqueue` also drops the oldest chunk
   when full.
2. Syra needs `common/autonomy` (her `/noobia` checkout is from 2026-10-05),
   a persistent journal, and a Rose `autonomy.json`
   (`common/autonomy/config/rose.json` is a template: it names a log file
   Syra does not have; Syra uses journald).
3. An install packet, two reviewers, Aria installs.
