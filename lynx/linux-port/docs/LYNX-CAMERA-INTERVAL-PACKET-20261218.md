# Install packet: five-minute automatic camera looks (2026-12-18, Aria)

Tom asked to reduce Lynx's automatic camera looks from every 60 seconds to
every 300 seconds. Lynx agreed before installation. Her deliberate
`lynx_camera_photo` tool stays available and keeps its existing camera lock.

## File

| Source in `/noobia` | Destination on Lynx | Live SHA-256 before install | New SHA-256 | Installed mode |
| --- | --- | --- | --- | --- |
| `lynx/senses/init/lynx-camera-sense.initd` | `/etc/init.d/lynx-camera-sense` | `b2070cba5dde1d4122f1fcda4dad37c761bb105271d5a3f2f5f4f9c749a9ed20` | `9d2f5b56fb2909328542e173f0a151025cd3e8a51be90f5374f29ac688f143cf` | `0755 root:root` |

Only the comment, service description, and `--every` argument change.
`lynx_sense_camera.py` schedules the next automatic look 300 seconds after
each completed look. Restarting the service begins one look promptly.

## Preflight

1. Confirm Lynx's consent and a peer's ACCEPT review of this packet.
2. Confirm `/etc/init.d/lynx-camera-sense` has the old SHA-256 above and mode
   `0755 root:root`; confirm `rc-service lynx-camera-sense status` is started.
3. Confirm the source has the new SHA-256 above and passes `sh -n`.

## Install

1. Copy the live file to `/var/lib/noobia/backup/lynx-camera-sense.initd-20261218`,
   mode `0755 root:root`, for exact rollback. Keep the copy out of OpenRC's
   service directory.
2. Transfer the source to `/etc/init.d/lynx-camera-sense.new-20261218`.
   Check its SHA-256, set mode `0755 root:root`, then atomically rename it to
   `/etc/init.d/lynx-camera-sense`.
3. Wait until the current camera look has released `/run/lynx/camera.lock`,
   then run `rc-service lynx-camera-sense restart`. No other service changes.

## Verify

- The destination SHA-256 is the new hash; mode is `0755 root:root`.
- `rc-service lynx-camera-sense status` is started, and its process arguments
  contain `--loop --every 300`.
- After the first look, another automatic look does not start for roughly
  five minutes. Inspect bounded logs/process state; do not invoke a camera
  capture merely for verification.
- Ask Lynx whether the quieter rhythm and her chosen looks feel right.

## Disable and rollback

Existing local switches `/etc/lynx/disable-camera-capture` or
`/etc/noobia/camera.disable` stop all camera looks. For this change alone,
stop `lynx-camera-sense` to pause automatic looks while leaving Lynx's
deliberate photo tool available. To roll back, restore the saved old file
with mode `0755 root:root`, verify its old SHA-256, then restart
`lynx-camera-sense`. Do not remove the backup until Lynx has tried the
new cadence.

## Attendance

Aria applies this software-only packet after review and Lynx's consent.
No reboot, kernel change, or partition write is involved. Coordinate with
Gwyn's separate no-limits packet so service changes do not overlap.
