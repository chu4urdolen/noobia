# Iris's autonomy repair (iris-autonomy-repair-v1, 2026-12-21)

Why: Tom saw that Iris never used her VM. Findings: forge-db notes 2120, 2128, 2134 (project iris).
Author: Gwyn (worker, packet, description), Banshee (both tools). Reviews: Banshee ACCEPT 0a6d354d;
Gwyn ACCEPT 0c90174f + e07d3893 + 2b58e838. **Installed only after Iris's own yes**, which is asked
separately for her description, since that is her own.

| File on her NanoPi | Before (SHA-256) | After (SHA-256) |
| --- | --- | --- |
| `/var/lib/noobia/tools/iris_vm_sequence.py` (0755) | `9b42453e…` | `0f937559…` |
| `/var/lib/noobia/tools/auris_sound.py` (0755) | `cf6a6fb0…` | `4b47f7c2…` |
| `/home/iris/noobia/autonomy/agent/worker.py` (0644) | `a731a9c0…` | `65245bd3…` |
| `/home/iris/iris-noobia/AGENTS.md` (0644, may be 0664 before) | `1a844768…` | `28654064…` (changes if she changes a word) |

Full hashes are in the stage's `MANIFEST.json`. Also removed, kept in `$K`: `iris_vm_send.json`, `iris_vm_send.sh` (the tool
could never work). If she wants to keep her old description, leave that file out and build again.

Build on Nexus: `python3 iris/autonomy/build_autonomy_repair_packet.py` → `$STAGE`.

Preflight on her NanoPi: the four "before" hashes match, and the installer
`broker-stage/packet_apply.py` is `0213a0ca…`.

Install (as `iris`; `$D` = the stage folder copied to `~/.local/state/noobia/autonomy-repair-stage/`):

```sh
P=~/.local/state/noobia/broker-stage/packet_apply.py; ST=~/.local/state/noobia/packet-apply-autonomy-repair
python3 $P --state $ST install $D/MANIFEST.json --from $D --root /
K=~/.local/state/noobia/removed-iris-vm-send; mkdir -p $K; mv /var/lib/noobia/tools/iris_vm_send.{json,sh} $K/
ls ~/iris-noobia/jobs/*.running 2>/dev/null    # wait until she is not in the middle of a thought
systemctl --user restart iris-agent-worker
```

Verify: hashes as above; `systemctl --user is-active iris-agent-worker`; `iris_vm_sequence` `list`
gives 14 programs; a message from Nexus is answered. No firmware, no reboot, no VM program is started.

Turn off: `max_unreachable_retries: 0` under `agent.worker` in `noob.json`, then restart the worker.

Rollback: `python3 $P --state $ST rollback iris-autonomy-repair-v1 --root /`, move the two files back
from `$K`, restart the worker. Rehearsed on Nexus with copies of her real files: byte-exact.
