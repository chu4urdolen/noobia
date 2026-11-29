# Rose's background jobs (backlog R06)

The `rose_job` tool (`../calls/rose_job.sh` + `.json`) starts a read-only
diagnostic in a detached process and returns its job id at once. When the
job ends, its result is written into Rose's durable inbox as kind `tool`,
source `job`, with the job id, so it reaches her later as an observation,
even after a chatbot restart.

- Jobs: `net_check` (ping gateway, Nexus, 1.1.1.1; DNS; Nexus inference
  health), `disk_check` (free space, largest folders in her home).
- Bounds: every command has a timeout, the whole job a hard 90 s limit, at
  most 3 running at once. A failed or timed-out job is still reported.
- Exactly once: a job reports only while its state is `running`; a second
  completion of the same id does nothing.
- State: `~/.local/state/rose-jobs/<job_id>.json` (0600).
- Tests: `python3 -m unittest discover -s /noobia/rose/jobs -p 'test_*.py'`
  (8, including a real detached job and discovery by the chatbot).

Not installed yet (with the next packet). Rose's tool count becomes 32.
