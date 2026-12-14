# Iris reply filter: Neo install packet

Status: staged on Nexus; **not installed**. Dushich accepted source commit
`487de8d3`; packet review and Iris/Noob approval remain.

`python3 iris/autonomy/build_reply_filter_packet.py` produces the ignored stage
`iris/private/reply-filter-staging/iris-reply-filter-v1-8d4e966c430b`.
Packet ID: `iris-reply-filter-v1`. `MANIFEST.json` SHA-256:
`8d4e966c430b815e6a0c8f32d8f91985a5079ebf760572f252e8d020b294a5ed`.
Its sole file is `home/iris/noobia/autonomy/agent/agent.py`, mode `0644`,
SHA-256 `dccfae20521fbc82546a5c1c0bdc9af531388727a3d0cde08bfe5e5bb1b16e15`.
It replaces the installed agent file, whose observed SHA-256 on 2026-12-14 was
`cc91083db1607296b2c85387b60ddd47f2808004f042cbe245781b996df8f882`.

## Preflight

1. Nexus: rebuild the packet; confirm the manifest hash above, run
   `python3 -m unittest common.autonomy.agent.test_agent -q` (33 pass), and
   `git diff --check`.
2. Neo, over the pinned `noobia_neo` SSH tunnel: confirm UID `iris`, free disk,
   the current `agent.py` hash above, an active `iris-agent-worker.service`,
   the absence of `iris-reply-filter-v1` in its dedicated packet receipt list,
   and no symlink along `/home/iris/noobia/autonomy/agent/agent.py`.
3. Confirm Iris's review of this speech change and Noob's approval. Install
   when Iris has no running agent job. The existing worker launches `agent.py`
   as a subprocess for each job, so no worker restart is needed.

## Install

Copy the exact stage directory to
`/home/iris/.local/state/noobia/reply-filter-stage/` on Neo through the pinned
SSH tunnel, then verify the remote manifest and source hashes against those
above. As `iris` on Neo:

```sh
/usr/bin/python3 /home/iris/.local/state/noobia/broker-stage/packet_apply.py \
  --state /home/iris/.local/state/noobia/packet-apply-reply-filter \
  install /home/iris/.local/state/noobia/reply-filter-stage/iris-reply-filter-v1-8d4e966c430b/MANIFEST.json \
  --from /home/iris/.local/state/noobia/reply-filter-stage/iris-reply-filter-v1-8d4e966c430b \
  --root /
```

Expected: `{"ok": true, "packet": "iris-reply-filter-v1", "files":
{"home/iris/noobia/autonomy/agent/agent.py": "replaced"}}`.

## Verify

Read-only: hash installed `agent.py` and confirm it matches the new SHA-256;
check the dedicated packet receipt `list` shows `iris-reply-filter-v1: installed`. Confirm
the worker remains active. A future normal reply exercises the filter; do not
prompt Iris merely to create speech for this test.

## Disable and rollback

The existing `/home/iris/iris-noobia/autonomy/disable` switch stops the worker
at its next check; `systemctl --user stop iris-agent-worker.service` stops it
immediately if needed. To restore the exact previous file, as `iris`:

```sh
/usr/bin/python3 /home/iris/.local/state/noobia/broker-stage/packet_apply.py \
  --state /home/iris/.local/state/noobia/packet-apply-reply-filter \
  rollback iris-reply-filter-v1 --root /
```

Expect `ok:true`, `agent.py: restored`, and the old SHA-256 above. Remove the
disable switch and restart the worker only if it was stopped for rollback.
Roll back this overlay before rolling back `iris-harness-v1`. Its receipt uses
a separate state because the harness receipt also lists `agent.py`; in one
state, `packet-apply` would keep the new file during reply-filter rollback.

Offline rehearsal with a throwaway root, a simulated installed harness receipt,
and a dedicated overlay state: install returned `ok:true/replaced`, installed
hash matched, rollback returned
`ok:true/restored`, and the original bytes were restored. No Neo file or
service was changed during staging or rehearsal.

Attendance: peer packet review, Iris review, and Noob approval before install;
Aria executes the install while available to observe and roll back.
