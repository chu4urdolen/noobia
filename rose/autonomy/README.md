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
- `senses.py` (R04): Rose's body senses on `common/autonomy/sensekit`:
  `body` (temperature band, throttling, free disk), `usb` (microphone,
  Lolth's Wi-Fi adapter, receiver attached/detached), `net` (Wi-Fi link,
  Nexus :8080 reachable), `service` (her user services). Change-driven,
  never per sample. Camera not polled (would compete with `rose_camera`).
  Observers verified read-only on Syra 2026-11-29.
- `patterns.json`: 14 patterns turning those lines into sentences for Rose
  ("Your microphone was unplugged."). Every Rose-bound event is P1 so its
  chunk closes at once and goes through the patterns; Rose's autonomyd must
  run **without** `harness.combine` (combine forwards unmatched lines when
  Aigel is off).
- Tests: `python3 -m unittest discover -s /noobia/rose/autonomy -p 'test_*.py'`
  (19: adapter, senses, patterns, and sense line -> real autonomyd -> inbox).

Only lines that match a pattern reach Rose; unmatched lines are Aigel's
business, not hers (Tom, 2026-11-29). With Aigel disabled they stay in
`events.db` only.

## Not installed yet

Nothing here runs on Syra. Before it can:

1. Syra needs `common/autonomy` (her `/noobia` checkout is from 2026-10-05),
   a persistent journal, and a Rose `autonomy.json`
   (`common/autonomy/config/rose.json` is a template: it names a log file
   Syra does not have; Syra uses journald).
2. An install packet, reviewed by Dushich (`rose/install/`).
