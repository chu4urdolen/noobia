# Iris OLED status correction: Neo packet

Status: installed on Neo at 2026-12-16 22:42 EET, with Iris's attended
stop cue and Noob's approval. This changes only Neo's
`/usr/local/bin/thread_display`. It checks `irisctl-usb status` to determine
whether the ESP link is present, so a failed DHT reading does not falsely show
"ESP link unavailable". The display's explicit stop/start behavior stays the
same. Source test: `bash common/neo/tests/test-thread-display.sh`.

Build with `python3 iris/autonomy/build_display_overlay_packet.py`. Packet ID:
`iris-display-overlay-v1`. Stage:
`iris/private/display-overlay-staging/iris-display-overlay-v1-8c2d6e3e141f`.
`MANIFEST.json` SHA-256:
`8c2d6e3e141f2193e3805a240df3236a0da7707b6db8d4f9c8db75c50b628c9d`.
Sole file `usr/local/bin/thread_display`, mode `0755`, SHA-256:
`00ae6176ecb5005bba2ef869b38831c0d63478e9991cd7f364fa5789981ee932`.
The installed file observed on 2026-12-16 is mode `0755`, SHA-256:
`2a4396ad998645403347c62d3ed290b216ab10c3c68cfa48875c46d6b5f71e54`.

## Preflight

1. Rebuild and confirm both hashes above; run the source test and `git diff --check`.
2. On Neo, confirm the old installed hash and mode, no symlink in the target
   path, free disk, `noob-neod` active, and that the dedicated receipt state
   lists no `iris-display-overlay-v1` packet.
3. Have another Noob review the packet. Obtain Iris's specific OK for one
   explicit stop/start of the OLED thread and Noob's approval for the install.
   No ESP reset or Neo service restart is part of this packet.

## Install

Copy the exact stage directory to
`/home/iris/.local/state/noobia/display-overlay-stage/` on Neo. Verify the
remote manifest and file hashes before installing. Run as root on Neo because
`/usr/local/bin/thread_display` is owned by root:

```sh
/usr/bin/python3 /home/iris/.local/state/noobia/broker-stage/packet_apply.py \
  --state /var/lib/noobia/packet-apply-iris-display-overlay \
  install /home/iris/.local/state/noobia/display-overlay-stage/iris-display-overlay-v1-8c2d6e3e141f/MANIFEST.json \
  --from /home/iris/.local/state/noobia/display-overlay-stage/iris-display-overlay-v1-8c2d6e3e141f \
  --root /
```

Expected: `ok:true`, `usr/local/bin/thread_display:replaced`. The running
thread retains its old script until an explicit `NEO_DISPLAY_STOP` followed
by `NEO_DISPLAY_START Iris_formatted.gif 5000`. Perform this one attended
cycle only after Iris agrees. Wait for `channel_busy=0` before start.

## Verify

Confirm the installed SHA-256 matches the new hash, receipt list contains
`iris-display-overlay-v1: installed`, and `NEO_DISPLAY_STATUS` reports a
running thread after the stop/start. Check the latest `/esp/.display.log`
overlay: during a sensor read failure with a live status response it should
show the IP and VM state, with `--C --%` for the missed climate sample. A
healthy sample should still show temperature and humidity. No forced DHT
failure is needed for live verification; the offline test covers it.

## Disable and rollback

`NEO_DISPLAY_STOP` is the immediate display disable switch. For a permanent
restore, explicitly stop the thread and run as root:

```sh
/usr/bin/python3 /home/iris/.local/state/noobia/broker-stage/packet_apply.py \
  --state /var/lib/noobia/packet-apply-iris-display-overlay \
  rollback iris-display-overlay-v1 --root /
```

Expect `ok:true`, `usr/local/bin/thread_display:restored`, and the old hash
above. Explicitly start the display if Iris wants it resumed. The dedicated
receipt state avoids collision with any earlier Neo packet that lists this
file; roll back this overlay before that earlier packet. Aria attends install
and rollback.

Offline rehearsal with the actual `packet_apply.py` in a throwaway root
returned `ok:true/replaced` on install and `ok:true/restored` on rollback;
the restored file matched the installed old version byte for byte.

## Live result (2026-12-16)

Preflight matched the old installed hash, staged manifest and new file hashes,
and a running OLED thread. Iris read the staged file and Dushich's ACCEPT
review (forge note #1611), then explicitly gave her stop cue. An initial
guarded stop attempt held because a job appeared. The next attempt verified
an empty job queue under its lock, then `NEO_DISPLAY_STOP` succeeded at
22:42:38 EET. `NEO_DISPLAY_STATUS` reported `channel_busy=0` before install.
Packet apply returned `ok:true/replaced`; installed SHA-256 matched the new
hash and the dedicated receipt listed the packet as installed. One explicit
`NEO_DISPLAY_START` resumed `Iris_formatted.gif` at 5000 ms. Status then
reported `running=1 channel_busy=1 type=thread`; VM `police_all` was RUN,
Wi-Fi connected, and the newest overlay showed IP, climate, BLE, and VM.
The offline test covers a missed climate sample; none was forced live.
