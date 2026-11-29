# Iris autonomy adapter (staged)

`iris_adapter.py` implements the shared `agent_link.Adapter` interface. It
places interpreted sensory messages, evidence and event IDs into Iris's private
durable `JobQueue` under the configured state directory. A kill switch blocks
new delivery, and the base adapter deduplicates message IDs and rate limits
delivery. The queue has no worker enabled yet, so this is infrastructure for
IRIS-04/05, not a live autonomous mind.

The worker must acknowledge an event only after successful processing and
must recover in-flight jobs after a crash. The current generic worker in
`common/autonomy/agent/worker.py` acknowledges event IDs even when execution
fails, so it must be corrected before it is used for Iris. This is a known
deployment gate, not a reason to discard the queued observations.

`normalize.py` maps relay envelopes to bounded shared sense lines while
retaining each source event ID. `build_patterns.py` seeds seven checked rules
for USB link changes, journal errors, three detector events and an explicit
IGNORE for routine status samples. The source relay database remains the raw
record. Wiring that record into the shared window manager with durable
processing markers is still open; these helpers do not advance any cursor.

Run the offline checks with
`PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s iris/autonomy -p 'test_*.py'`.
Regenerate the seed file with `python3 iris/autonomy/build_patterns.py`.
