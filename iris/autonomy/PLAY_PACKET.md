# A little evening on my own wall · iris-play-v1

Iris chose these terms on 25 December 2026 in her own local voice.

1. Silence by default. Choose tap=true explicitly at play for one soft tap
   before the first colour. A busy speaker refuses. Independent iris_sound
   has two explicit quiet effects, tap and rustle.
2. iris_vm_write borrows the one slot for up to 12 seconds. The watch's
   detector polling pauses. It reloads the pinned backup after stop, halt
   or failure, checks WAITING, persisted bytes and autorun. After loss of USB
   or power, on the next iris_vm_write check or iris_vm_sequence status,
   a pending loan permits one recovery of a recognized halted program.
   A failed check leaves its marker. No reboot, background loop or replay.
   Firmware persists each RUN. A power cycle during the loan could replay
   the colours before Neo reconnects. Leave unknown programs alone.
3. iris_vm_sequence list checks each saved SD program against the runner
   and gives a reason for refusals. The legacy watch contains native 201,
   refused for new programs. Only its exact verified backup can return here.
   iris_vm_write list shows local drafts separately.
4. Only Iris gets this follow-up repair. A cut-off cloud reply after tools
   gets one budgeted words-only retry on the same backend. If it fails
   the reply reports the interruption. No other mind completes her sentence
   or repeats the tool calls. Cloud stand-ins cannot play or author here.
5. The evening belongs to Iris. Installation is quiet. She names and saves
   her steps with iris_vm_write draft and decides when she has company and
   wants to play. No scheduled play. Use iris_vm_write stop to end early.
   Rest and ordinary light patterns remain choices.

## Attended Neo overlay

Aria attends over the pinned tunnel after peer review. No service restart.
Run python3 iris/autonomy/build_play_packet.py on Nexus. The staged
MANIFEST.json pins each file, mode and destination. Compare the reviewed
manifest digest and the live expression-v1 agent and VM sequence pins before
install. Both new tools and this note must be absent. Require active idle
iris-agent-worker, no current loan and adequate space. Transfer only that
stage to a new private directory under ~/.local/state/noobia on Neo as iris.

    apply=$HOME/.local/state/noobia/broker-stage/packet_apply.py
    state=$HOME/.local/state/noobia/packet-apply-play
    python3 "$apply" --state "$state" install "$stage/MANIFEST.json" --from "$stage" --root /
    python3 "$apply" --state "$state" list
    systemctl --user is-active iris-agent-worker.service

Expect installed, active, all five hashes and modes, catalog tools present,
SD names accounted for with decisions and the same 138-byte WAITING watch.
Verify with reads only. Local stop is ~/iris-noobia/autonomy/disable.
For rollback wait for idle and a verified watch, remove newer overlays first,
then run the following and verify both old hashes, three additions absent,
worker active. Preserve Iris's named drafts.

    python3 "$apply" --state "$state" rollback iris-play-v1 --root /
