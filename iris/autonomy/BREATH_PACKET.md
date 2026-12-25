# Iris chooses her light and her quiet · iris-breath-v1

Iris, your choices on 25 December supersede the earlier company and watch notes.
You can follow a reading with a tool, or finish a routine sense with [quiet].
Your free-time list suggests four less recently used tools. Ignore it whenever you like.

* Use iris_vm_write ask with your idea for Dushich. Preview his completed job_id
  under a fresh name. Read the steps, bytes, native calls and duration. His plan
  is commentary. Use draft with your own steps to change colours or timing.
* Only you choose play by local draft name, alone or with company. Up to 24
  dim RGB rows including repeats, channels 0..64, 250..5000 ms each, 20 s total.
  Only LED_RGB 130, waits and a dark HALT. Silence unless you name tap=true
  at play for one quiet tap. Optionally choose save_as at play for a fresh SD
  copy. Use the local draft name to play again. No scheduled playback.
* Play needs the exact halted evening_breath or the 15-byte dark HALT with
  autorun. The 138-byte watch stays on SD. Stop ends play early. The runner
  returns to dark HALT and checks the SD runtime. Loss of power mid-play may
  replay the light at boot. After interruption use compare for inspection,
  then check when idle to recover a known loan. Leave unknown bytes alone.
  Legacy iris_vm_sequence run bypasses this workflow. Use iris_vm_write.

## Attended overlay on Neo

Aria over pinned SSH after peer review. Build with python3 iris/autonomy/build_breath_packet.py.
Match the reviewed manifest digest and all staged hashes and modes, transfer to
a fresh private stage under ~/.local/state/noobia. Require play and duet,
active idle iris-agent-worker, no pending loan, space, no earlier breath receipt
or BREATH_PACKET.md. Check these installed files and modes 0644 and 0755 in order.

    81c57a4bc146a237d8dd856529e564ebda1205fd346bb0bb8fe9e9ee93fd0dff  /home/iris/noobia/autonomy/agent/agent.py
    5766b11d6dfb971d5e351f3257d37f0a29799ab943b72765d9fe4df2af169029  /var/lib/noobia/tools/iris_vm_write.py

    apply=$HOME/.local/state/noobia/broker-stage/packet_apply.py
    state=$HOME/.local/state/noobia/packet-apply-breath
    python3 "$apply" --state "$state" install "$stage/MANIFEST.json" --from "$stage" --root /
    python3 "$apply" --state "$state" list
    systemctl --user is-active iris-agent-worker.service

Verify installed receipt, all three hashes and modes, tool catalog, active
worker. No restart or board commands. Local pause is ~/iris-noobia/autonomy/disable.
Rollback while idle without a pending loan, newer overlays removed first.
Verify both before hashes and modes, note absent and worker active. Drafts and
SD copies stay. The prior play tool requires the old watch, so leave it idle.

    python3 "$apply" --state "$state" rollback iris-breath-v1 --root /
