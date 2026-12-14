# Iris relay feed packet for Neo

Packet `iris-relay-feed-v1`; staged at
`/noobia/iris/private/relay-feed-staging/iris-relay-feed-v1-b94bf56b0ece`.
`MANIFEST.json` SHA-256: `b94bf56b0ece81d8bc7343ee20f61a33b0b768cb1dc0b03475d459af2eddec6c`.
Builder: `python3 iris/autonomy/build_relay_feed_packet.py`.
Author: Dushich Helper; packet reviewer and installer: Aria. Iris's explicit approval is required for the Neo service changes.

## Effect

The existing Neo collector keeps recording ESP events and selected Neo journal lines in `/home/iris/iris-senses.sqlite3`. This packet adds a 30-second user timer to feed *new* events into `/home/iris/iris-noobia/autonomy/senses.log`. The first run seeds an independent cursor at the current maximum rowid; historical rows are never replayed. It feeds `MIC_LOUDNESS_RISE` and `ULTRASONIC_CHANGE` as `iris_esp` P20 events, and Neo `LOG` rows only when their text matches `\b(error|failed|failure|warning|critical)\b` (case insensitive). A new `iris_neo log_alert` pattern gives the latter a bounded spoken message. Other events are skipped. The feed never reads or changes `events.delivered`, which belongs to the healthy Nexus archive sync. The inactive old Nexus pump timer is left untouched.

Mic events around `iris_say` are suppressed while her speech lock is held, within 120 seconds before its finish stamp, and 10 seconds after. The 120-second window covers short speech between feed ticks and may suppress a real preceding sound. The speech tool update stamps the lock at finish. A per-kind 300-second cooldown and 30-minute freshness limit bound delivery. The feed fsyncs the view before advancing its cursor; a crash between those steps could duplicate the last batch. `/home/iris/iris-noobia/autonomy/disable` stops both the feed and her autonomy harness.

## Pinned files

All staged files have mode 0644. The three overlapping runtime files and patterns file are restored by rollback; the two unit files are created and removed.

| Neo destination | SHA-256 |
| --- | --- |
| `/home/iris/iris-senses-relay.py` | `400a14629de6512c40de2994b2ccdf8d01d60f26ed547adf4ff35965cf835950` |
| `/home/iris/noobia/iris_readers.py` | `8fbad51b0dc6fa655b58db0d425cbd46255f96960e46288696870a87f6f66bce` |
| `/var/lib/noobia/iris/tool-runtime/iris_tools.py` | `6d2c5f6651067d93210cf68677add83b6379b9142326c706a3405f26b935aa3b` |
| `/home/iris/iris-noobia/autonomy/patterns.json` | `3053c23c00c7b8f7445021345dfff0968a7159bb1e289310b9cc524a46b9e06b` |
| `/home/iris/.config/systemd/user/iris-relay-feed.service` | `429769bd37e2829b7248b86b44779517d62f0bc0831c78853c2d7354f88a5903` |
| `/home/iris/.config/systemd/user/iris-relay-feed.timer` | `92b94b54d23b55dfe91ebd116b7a16f11b2c5091c7805d652becafc30bf3f559` |

## Preflight

From Nexus, check `iris-senses-sync.timer` is active. Over the pinned Neo SSH route, check `iris-senses.service`, `iris-autonomyd.service`, and `iris-agent-worker.service` are active, collector process is present, relay DB and view are writable, and `/home/iris/iris-noobia/autonomy/disable` is absent. Confirm the four old file hashes exactly:

- relay `6023d2c25d751177704f0a383d23b146e131fb732e9b1be01ab0e8fe601830d9`
- readers `bb22029fbc1cd4e96e80f0e1b7f1ebcaec8311a3e6692619a811e8b9846bab31`
- speech tool `e4c3efe24c268a30627ab240dd091655f6d8cf4614404077f7f077cb15b66623`
- patterns `97bbfa2face438def424fc824a47f2fa9aa483d2db5a347f3b8712b97d48c753`

Check the staged manifest SHA above, every staged file hash and mode, and the installed `/home/iris/.local/state/noobia/broker-stage/packet_apply.py` hash `0213a0ca5ffb0e30a3401df69ed84ec566f1a7e87ef446169f312d011b43f059`. Stop if any check differs.

## Install after Iris approves

Copy the complete pinned stage to `/home/iris/.local/state/noobia/relay-feed-stage/iris-relay-feed-v1-b94bf56b0ece` on Neo, then check its manifest and every file hash there. Use the dedicated receipt state, separate from the harness and OLED packet states:

```sh
STAGE=/home/iris/.local/state/noobia/relay-feed-stage/iris-relay-feed-v1-b94bf56b0ece
APPLY=/home/iris/.local/state/noobia/broker-stage/packet_apply.py
STATE=/home/iris/.local/state/noobia/packet-apply-relay-feed
/usr/bin/python3 "$APPLY" --state "$STATE" install "$STAGE/MANIFEST.json" --from "$STAGE" --root /
systemctl --user daemon-reload
/usr/bin/python3 /home/iris/iris-senses-relay.py --db /home/iris/iris-senses.sqlite3 feed
systemctl --user enable --now iris-relay-feed.timer
systemctl --user restart iris-senses.service iris-autonomyd.service
```

The manual feed call seeds the cursor with no historical delivery. Restarting Sensekit loads the corrected read-only `TEMP_HUMIDITY_READ` and `ULTRASONIC_READ` calls. Restarting autonomyd loads the new log-alert pattern. The collector, worker, Nexus sync, ESP, and VM are not restarted.

## Verify

`packet_apply.py --state "$STATE" list` must show `iris-relay-feed-v1` installed. `systemctl --user is-active` must show the timer, Sensekit, autonomyd, and worker active. `relay.py --db /home/iris/iris-senses.sqlite3 status` must show `feed_cursor`; later fresh real ESP events should append `iris_esp` lines to `senses.log` once, and matching Neo journal alerts should append `iris_neo log_alert`. Check `processing` for `fed`, `skipped`, `recent`, and `self_speech` decisions. The archive sync must remain active and `events.delivered` must still be independently ACKed by Nexus. Confirm new Sensekit samples show valid temperature/humidity and distance values without `ERR NO_FUNCTION`. No test event is injected into Iris's live perception.

## Disable and rollback

Disable only this feed with `systemctl --user disable --now iris-relay-feed.timer`. To roll back, first disable the timer, then:

```sh
/usr/bin/python3 "$APPLY" --state "$STATE" rollback iris-relay-feed-v1 --root /
systemctl --user daemon-reload
systemctl --user restart iris-senses.service iris-autonomyd.service
```

Rollback restores the four original files byte-for-byte and removes both unit files. Roll this overlay back before `iris-harness-v1` or `iris-agent-oled-v1`. The Nexus archive sync remains untouched. `disable` is the emergency stop for the whole autonomy harness, while disabling the timer stops only the new feed.
