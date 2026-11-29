# Iris autonomy queue and worker

`iris_adapter.py` implements the shared `agent_link.Adapter` interface. It
places interpreted sensory messages, evidence and event IDs into Iris's private
durable `JobQueue` under the configured state directory. A kill switch blocks
new delivery, and the base adapter deduplicates message IDs and rate limits
delivery. `pump.py` transfers relay observations with durable processing
markers; an actual ESP microphone detector event reached the queue on
2026-11-29. `worker.py` is an independent, single-instance local inference
worker with retry and response persistence. A manual turn produced and
persisted a local Qwen reply on 2026-11-29; its periodic service is not yet
enabled. See `INSTALL.md` for the review and activation gate.

The worker finishes a job only after recording the response and recovers
in-flight jobs after a crash. The current generic worker in
`common/autonomy/agent/worker.py` acknowledges event IDs even when execution
fails, so it must be corrected before it is used for Iris. This is a known
deployment gate, not a reason to discard the queued observations.

`normalize.py` maps relay envelopes to bounded shared sense lines while
retaining each source event ID and UTC capture time. `build_patterns.py` seeds
eight checked rules for USB link changes, journal errors, four detector events and an explicit
IGNORE for routine status samples. The source relay database remains the raw
record. `pump.py` uses the raw relay DB as its durable input and records each
queued, ignored, or transient link observation in `processing`. Time and count
windows are still open.

`common/autonomy/config/iris.json` now points at Iris's actual `/noobia`
paths and passes the shared config validator. The common `autonomyd` harness
is not enabled for Iris because its file view is not wired to the SQLite
relay; `pump.py` is the source-to-queue route. Do not start both routes
against the same observations.

Run the offline checks with
`PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s iris/autonomy -p 'test_*.py'`.
Regenerate the seed file with `python3 iris/autonomy/build_patterns.py`.
