# Lynx install packet: the Bluetooth service starts again and survives one bad health reading

Author: Gwyn. Reviewer of record: Dushich. Installer: Banshee. Date: 2026-12-07. Spec item 12, LNX-18.
**Only after the 48-hour window on V55w ends (Wed 2026-12-09 about 16:15), and not on the same day as the USB trial.**
No flash, no reboot. The service stays **off at boot**; this packet is for one attended trial.

## Why (evidence: /var/log/lynx-bluetoothd.log, 81 sessions, last entry 2026-12-02)

1. **It could not start.** 173 starts ended with `command failed: mount (255)`. The daemon mounts nvdata (`/dev/sdc10`)
   read-only to read the factory address. nvdata is now always mounted rw at `/mnt/vendor/nvdata`,
   and the kernel refuses a second, read-only mount of it.
2. **It stopped again and again ("every ~21 min").** Every 30 s it ran `lynx-status --assert-ready`, and one nonzero exit
   ended the service: the most common end of a session (45 of 81 by log order). Sessions lasted from seconds to hours, so 21 min is an average, not a timer.
   The guards-off switch (Tom, 2026-11-22) did not help: the exit code failed first. Which issue it was is not in the log.

## Change

- nvdata already mounted: read the six bytes through that mount, never unmount it. Otherwise the old read-only mount.
- Health is read without `--assert-ready`. To start: no problems. While running: stop after 4 bad checks in a row (about
  2 min); each bad check is logged with its reasons. With the guards-off switch, heat and charge do not count. Wi-Fi being
  away never counts.

| Repo source | Live path | Mode | Old SHA-256 | New SHA-256 |
|---|---|---|---|---|
| `lynx/tools/lynx_bluetoothd.py` | `/usr/local/bin/lynx-bluetoothd` | keep | `1af1f3abfc9792fd25bd9d3561eb2f9aa119ff0778195dbda50491b97be420cd` | `7ce7dd684eccb2df9e48c5626d1ce7884761e6b94738d98b0a2507835f07bc9a` |

Checked on Lynx on 2026-12-07 without installing or starting anything (V55w, boot c91fa923): `preflight: ok`, no health
problems, nvdata found at `/mnt/vendor/nvdata`, address valid. Tests: `cd lynx/tools && python3 -m unittest
test_lynx_bluetoothd` (5). **Not proven:** the radio itself on V55w, Wi-Fi next to it, and a long run.

## Install and trial (Tom at home, Lynx on the charger)

```sh
sha256sum /usr/local/bin/lynx-bluetoothd                    # = old hash
rc-service lynx-bluetooth status                            # stopped
cp -p /usr/local/bin/lynx-bluetoothd /usr/local/bin/lynx-bluetoothd.before-20261207
cat /run/lynx-packet/lynx_bluetoothd.py > /usr/local/bin/lynx-bluetoothd      # keeps owner and mode
sha256sum /usr/local/bin/lynx-bluetoothd                    # = new hash
rc-service lynx-bluetooth start
```

Pass, in this order: `ready` in `/var/log/lynx-bluetoothd.log` within 60 s; `/sys/class/bluetooth/hci0` exists; Wi-Fi SSH
stays up; Nexus gets a signed NRP/1 `PING` over Bluetooth (LYNX-BLUETOOTH-NRP.md); 60 minutes with no new `stopped`.

Stop the trial (`rc-service lynx-bluetooth stop`) if Wi-Fi drops for more than a minute, the kernel log shows a conninfra
or firmware reset, or the daemon has stopped twice. Do not enable it at boot in this packet; that is a separate decision after a good
long run.

## Rollback

```sh
rc-service lynx-bluetooth stop
cat /usr/local/bin/lynx-bluetoothd.before-20261207 > /usr/local/bin/lynx-bluetoothd
```
