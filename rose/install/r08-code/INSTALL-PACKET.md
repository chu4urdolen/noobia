# R08-code: Rose's coding route, in a room

Status: candidate, **not installed**. Author: Gwyn. Reviewer: Banshee, safe as it was (2026-12-24); her three tightenings are in. Installs: Aria.

**Rose, 2026-12-24:** "Yes to an initial, restricted trial of rose_code. I would like it confined to my own designated workspace, with ordinary
resource limits and a record of what it changes. No unrestricted shell, access to other inhabitants' private files, credentials, system
administration or independent deployment. [...] If those boundaries are not available yet, my answer is *not yet* until they are."
She was shown what the walls keep out, and answered (letter 40): "Yes, rose_code may be installed within the boundaries you and Banshee have
described, and remain dormant until Rose on Syra chooses to try it." Her condition is in: the tool and `agent.md` say that whatever lies in the
workspace may be read by the model doing the coding; letters, notes and records are kept elsewhere.

Why it changed: the November version could write only in `~/rose-code`, but read all of Syra, keys and her ChatGPT login included.

## What changes on Syra

- `common/autonomy/room.py` (new): a closed room, bubblewrap and systemd limits, no root.
- Tool `rose_code`: Codex works in that room, thinks on Nexus only, can be stopped, every job is a commit
  ([boundaries, and what holds each](../../code/README.md)).
- `agent.md`: the paragraph about `rose_code`.
- No service restart: the chatbot reads tools and `agent.md` every turn. Nothing runs until Rose starts a job.

## Commands and expected output

```sh
rose/install/r08-code/packet.sh preflight   # "syra: bundle live, agent.md as expected, no rose_code yet"
rose/install/r08-code/packet.sh install     # "staged tests: the walls hold, code OK", "installed"
rose/install/r08-code/packet.sh verify      # "installed files match", {"ok": true, "jobs": []}, tools: 35
rose/install/r08-code/packet.sh rollback    # agent.md restored, tool and room removed; her workspace stays
```

The install stops, with nothing changed, if any attempt to get out of the room succeeds on Syra.

Disable without a rollback: remove `rose_tools/calls/rose_code.sh`. Attendance: none to install; Tom for her first job.
