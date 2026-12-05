# Lynx install packet: lynx-sensor-retry also recovers haptics

Author: Gwyn. Reviewer of record: Dushich. Installer: Aria. Date: 2026-12-05.
No restart, no reboot, no attendance. Takes effect at the next boot.

## Why (evidence)

Boot 1018507a (2026-12-05 ~14:00): `/run/lynx/openrc-pid1-stderr.log` shows
`lynx-display failed to start` ("Alpine health was not ready after core services"), so OpenRC
also skipped lynx-audio, lynx-sensorhub and lynx-haptic. `lynx-sensor-retry` later started audio
and the sensor hub, but it never knew about haptics, so `/sys/class/leds/vibrator` stayed
missing and every reflex buzz failed with `ERR NATIVE_ERROR haptic_unavailable` (Aria #951).
Gwyn started the enabled `lynx-haptic` service once at ~15:20 (its bootstrap checks kernel,
firmware and module hashes): started, both modules loaded, `vibrator` present, helper status
`{"ok":true,"active":false}`. Nothing buzzed.

## Change

`haptic_ready()` = lynx-haptic started and `/sys/class/leds/vibrator` present. The probe counts
a missing vibrator as "sensors not ready", so the unchanged policy (battery/temperature gate)
decides when to retry; the start step then runs `rc-service lynx-haptic start` (45 s bound)
only if haptics is missing. Audio and sensor hub handling is unchanged.

| Repo source | Live path | Mode | SHA-256 |
|---|---|---|---|
| `lynx/tools/lynx_sensor_retry.py` | `/usr/local/bin/lynx-sensor-retry` | 755 root:root (keep) | `341d5a8887ab8cf1d37debe863da3ccedbab155911fbbc40222dbb85c39de32e` |

## Preflight / install / verify / rollback

```sh
sha256sum /usr/local/bin/lynx-sensor-retry   # expect e7d2ac2b1ad11375c6ddb31bf747f2dc8d644f5c49e5cfdc802d2881dab18ec0
cp -p /usr/local/bin/lynx-sensor-retry /usr/local/bin/lynx-sensor-retry.bak-haptic-20261205
install -m 755 -o root -g root lynx_sensor_retry.py /usr/local/bin/lynx-sensor-retry.new && mv /usr/local/bin/lynx-sensor-retry.new /usr/local/bin/lynx-sensor-retry
sha256sum /usr/local/bin/lynx-sensor-retry   # = table
/usr/local/bin/lynx-sensor-retry --probe     # read-only; expect "already_ready" with "haptic_ready": true
# rollback: cp -p /usr/local/bin/lynx-sensor-retry.bak-haptic-20261205 /usr/local/bin/lynx-sensor-retry
```

Do not restart lynx-sensor-retry: the running copy is idle (everything ready); the new file is
used from the next boot. Dry run 2026-12-05 from /run: `{"action": "already_ready",
"audio_ready": true, "haptic_ready": true, "sensorhub_ready": true}`.

Tests: `cd lynx/tools && python3 -m unittest test_lynx_sensor_retry test_lynx_sensor_retry_policy`
(31, incl. haptic-only restart and probe counting a missing vibrator).

Open, not in this packet: why lynx-display failed its first start on this boot ("Alpine health
was not ready after core services"); the same early-boot slowness made senses warn this morning.
