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

Run the offline checks with
`PYTHONDONTWRITEBYTECODE=1 python3 -m unittest discover -s iris/autonomy -p 'test_*.py'`.
