# Lynx Install Packet — NA-13/14: event states become true (delivered, acked, ignored)

- **Author:** Gwyn, 2026-12-10. **Status:** READY FOR REVIEW (Dushich), then install + one autonomyd restart.
- **Problem (live, read-only 2026-12-10):** all 11,587 rows in `/var/lib/noobia/autonomy/events.db`
  were `captured`. The adapter and worker already carry and ack `event_ids`, but the harness never
  put IDs on its messages, so nothing was ever delivered, acked or ignored.
- **Change:** the harness gets optional `event_hooks` (autonomyd passes them when the event store is on):
  - each delivered message carries the IDs of its evidence lines (the oldest still-`captured` event
    with exactly that text, within 24 h). Once the adapter accepts the message, those IDs are marked
    `delivered` with the message ID as batch, and the worker's existing `ack_events` acks them when the job ends;
  - its three existing drop paths now mark the line `ignored` with a reason (`ranker_ignore_pattern`,
    `camera_no_objects`, `hearing_status_sample`). Nothing new is dropped (NA-13's policy question,
    Tom's decision #3, is untouched);
  - store errors are logged and never stop delivery.
- **Not in this packet:** automatic re-delivery of `delivered`-but-unacked events after a restart (NA-14's
  last part). The job queue already survives restarts, so re-delivering could duplicate. It needs its own
  design. Lines beyond a message's 10 evidence lines stay `captured`.
- **Drift found and resolved:** the phone's `harness.py` (`8f1db115…`) and `events.py` (`6ba46bc0…`) were
  older than the repo. The only live-only edit, a `sys.path` insert before `import stream_logger`, is covered
  by the repo's standalone import fallback (`stream_logger.py` sits in the same folder).

## Files (Lynx `/usr/local/lib/noobia/autonomy/`, root 0644)

| File | Live now | New (repo) |
| --- | --- | --- |
| harness.py | `8f1db11588ef59d3…` | `8610b55edc68f8596e7ce7474031c4d9763c12cb21168f479922f67a0854db45` |
| events.py | `6ba46bc056d8afe9…` | `c94a4b90ee861e8cdd97fe1324a2744f4755c39aaf6dc26510f61cfbbe819834` |
| autonomyd.py | `160d0a8c072851d9…` | `1ec56be186f6bdfb71a3493911254433c44cbd67ff5def7105d2dba3888d8df4` |

## Rehearsal on Lynx (2026-12-10, nothing live touched)

New files in `/run/lynx/na14` imported with her live modules; a copy of her real events.db:
lookup of 10 lines 20.5 ms, ignore 0.3 ms, states delivered/acked/ignored correct. Folder removed.

## Install (attended or not; one restart of noobia-autonomyd)

```sh
cd /usr/local/lib/noobia/autonomy
for f in harness.py events.py autonomyd.py; do cp -p $f $f.bak-gwyn-na14-20261210; done
# copy the three new files in, check the three hashes above, then:
python3 -c "import sys; sys.path.insert(0,'.'); import autonomyd" && rc-service noobia-autonomyd restart
```

## Verify

Within a few minutes of senses: `python3 -c "import sqlite3;c=sqlite3.connect('file:/var/lib/noobia/autonomy/events.db?mode=ro',uri=True);print(c.execute('select state,count(*) from events group by state').fetchall())"`
shows `delivered` / `acked` / `ignored` rows next to `captured`. `lynx-selftest run` passes. Her replies continue.

## Rollback

`for f in harness.py events.py autonomyd.py; do cp -p $f.bak-gwyn-na14-20261210 $f; done; rc-service noobia-autonomyd restart`

## Tests

`noobia-test common/autonomy`: 50/50 files, 421 tests OK. New: `common/autonomy/test_event_state_wiring.py`. It tests
distinct IDs for identical lines, the lookback window, ignore-newest, a delivered message marked then acked, a refused
delivery staying captured then marked on retry, null-perception drops recorded as ignored, store errors never
stopping delivery, and unchanged behaviour without hooks.
