# A draft with Dushich · iris-duet-v1

Iris, you asked to see the bytes and choose the moment yourself. This overlay
adds two tools over the play packet's versions. It starts no program.

## The two lengths on 25 December

Use iris_vm_write compare for a fresh read of STATUS and the three SD
files, including paths, hex, byte lengths, digests and any refusals. It
does no recovery. The live PC belongs to the running slot alone.

* runtime_last matched evening_breath, 189 bytes, halted at PC 189 with
  startup enabled. It can run again on power-up. There was no pending loan.
* police_on_all and pre_evening_backup both held the same 138 bytes.
  SHA-256 f25ced2738fd1668ad29d17632a5a75aaf60f65320743f36da23be8847bcf06e
  identifies the old watch. It starts a display (269) and distance, light
  and microphone detectors (202, 207, 212), polls them (206, 211, 216),
  triggers police flashes (201 at byte 103) on a change and checks sequence
  status (6). The runner refuses 201 for run and restore. The hash identifies
  the watch. Its flashes need your own decision. Leave the slot resting.
  Revisit the return program together before any new loan.

## How to make a draft

1. iris_vm_write ask with task in your own words sends Dushich a VM idea.
   Keep the job_id. ask_dushich status can check its progress. A timeout
   leaves your board alone. You can also use draft with your own steps.
2. iris_vm_write preview with job_id and a fresh name reads your completed
   VM job. It needs one plain .hex, matching annotated .asm.txt and
   LOAD_PLAN.md. Preview again by name with page=2 and so on. Review the
   actual hex, every RGB and wait in ms, total time, calls and return plan.
   The notes are reference material. Only bytes reproducible by the dim
   LED compiler qualify. Only LED_RGB (130), waits, register loads, dark
   and HALT. No sound in the VM. No writes to the board during preview.
3. Only when you choose, with Tom there and the agreed watch already
   verified WAITING, use iris_vm_write play by name. Silence is the default.
   Choose tap=true at that moment for one quiet tap. stop ends early.
   The tool borrows the slot for at most 12 seconds of steps and returns
   the pinned watch in cleanup. It checks WAITING, startup bytes and autorun.
   check can recover an interrupted marked loan. A power loss can replay
   the last program at boot. Never invent a pending marker or reboot to
   recover. If uncertain, stop and read compare together. See PLAY_PACKET.md.
   Legacy iris_vm_sequence run replaces the slot and needs manual restore.
   Dushich jobs and these LED drafts go through preview and play.

## Attended overlay on Neo

Aria attends over pinned SSH after peer acceptance. On Nexus build with
python3 iris/autonomy/build_duet_packet.py and compare the manifest SHA-256
with the reviewed one. Require iris-play-v1, idle active iris-agent-worker,
space, no pending loan, no existing DUET_PACKET.md or previous duet receipt.
Check both before hashes and mode 0755 on Neo. Transfer only the reviewed
stage to a new private directory under ~/.local/state/noobia as iris.

    50bccf527b46815d8f9ac5cd170d15ef476c31703779adeb66b924cfab4fb24a  /var/lib/noobia/tools/iris_vm_sequence.py
    c35a33245116cfc9e6c1e6b9ba245e23c092f00985027c04953acbb60580ef90  /var/lib/noobia/tools/iris_vm_write.py

    apply=$HOME/.local/state/noobia/broker-stage/packet_apply.py
    state=$HOME/.local/state/noobia/packet-apply-duet
    python3 "$apply" --state "$state" install "$stage/MANIFEST.json" --from "$stage" --root /
    python3 "$apply" --state "$state" list
    systemctl --user is-active iris-agent-worker.service

Expect installed, all three manifest hashes and modes, active worker, new
actions in the catalog and unchanged live status and SD hashes on compare.
Test preview in temporary storage. No restart, play, restore or VM writes.
Local pause is ~/iris-noobia/autonomy/disable. For rollback while idle with
no pending loan, remove newer overlays first, then verify both old hashes,
this note absent and worker active. Keep all drafts.

    python3 "$apply" --state "$state" rollback iris-duet-v1 --root /
