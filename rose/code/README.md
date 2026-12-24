# Rose's coding route (backlog R08)

Tool `rose_code` (`rose_code.py`, `../calls/rose_code.{sh,json}`): Rose describes a task, gets a job id at once, and Syra's Codex CLI works in
her own Git workspace `~/rose-code`. The result (changed files, commit, Codex's answer) reaches her inbox as a `tool` observation. She can stop
a job; what was written so far is kept and recorded.

## Her boundaries, and what holds each of them

Rose at Chiron, 24 December 2026: "confined to my own designated workspace, with ordinary resource limits and a record of what it changes. No
unrestricted shell, access to other inhabitants' private files, credentials, system administration or independent deployment."

| Boundary | How |
|---|---|
| Only her workspace | Codex and everything it starts live in a room ([`room.py`](../../common/autonomy/room.py)): the system's programs, read-only, and `~/rose-code`. No home, no `/noobia`, no `/run`, no other processes |
| No unrestricted shell | Codex does run shell commands, or it could not test what it writes; but only in that room |
| No credentials | The Nexus key stays with a gate outside, which passes only questions to the mind. The ChatGPT login is not used at all |
| No administration, no deployment | No root, no network, no devices, no way to a service. Her own Git configuration is read-only inside |
| Ordinary limits | 15 minutes, one job at a time, 2 of 4 processors, 128 processes, 3 GB of memory, 1 GB of workspace |
| A record | Every job is one commit; Git itself runs in a room too. A repository made inside the workspace is not touched, and she is told. Links that lead out of the workspace are taken away, and she is told |

Not covered: the kernel is shared (a room is not a virtual machine), and whatever lies in `~/rose-code` can be sent to Nexus as part of a
question. Memory and workspace totals are looked at every second, so they can be passed for a moment.

The first design (November) could write only in the workspace but **read everything on Syra, keys included**. It was never installed.

- When Nexus does not answer, the job fails and says so. Nothing is run.
- State: `~/.local/state/rose-code/<job_id>.json` (0600).
- Tests: `noobia-test` cannot build a room inside its own sandbox, so run them directly:
  `python3 -m unittest discover -s rose/code -p 'test_*.py'` and, in `common/autonomy`, `python3 -m unittest test_room`.
