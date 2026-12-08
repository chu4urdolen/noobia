# Nexus backup

An encrypted copy of what only Nexus has, on Argus's Pi (`/noobia/argus/nexus-backup`, with his agreement, 2026-12-08).
`nexus-backup` (`common/backup/nexus_backup.py`) uses restic over Nexus's existing SSH route; nothing runs on the Pi.

| Job | What | When |
| --- | --- | --- |
| `nexus-backup run` | every `*/private` folder, forge memory, Forge talk | daily at 20:30 (user timer `nexus-backup.timer`; catches up after Nexus was off) |
| `nexus-backup run-lynx` | `lynx/backups` (about 8 GB) | by hand after a new Lynx backup, best over a cable: the Wi-Fi manages about 0.4 MB/s |
| `nexus-backup status` | last good nightly copy; exit 1 when it is older than 3 days | any time |

Each nightly run restores forge memory from the new snapshot and checks it before it counts. Kept: 7 daily, 5 weekly, and 6 monthly
copies; for Lynx's backups, the last 3. Not included: code (GitHub), models and runtimes, `dushich/private/tmp`, and SSH keys
in `/home/aria/.ssh`.

**The key** is `common/private/nexus-backup.key`. It must never go to the Pi, Git, forge memory, or a chat. If Nexus's disk dies, the
backup can only be read with a copy kept elsewhere. **No such copy exists yet (2026-12-08):** Argus wants it off his Pi, and Lynx
was asked and said no.

## Restore

On any Linux machine with `restic`, SSH access to the Pi as `argus`, and the key in a file:

```sh
export RESTIC_REPOSITORY=sftp:argus:/noobia/argus/nexus-backup RESTIC_PASSWORD_FILE=/path/to/nexus-backup.key
restic snapshots
restic restore latest --tag nexus --target /some/empty/folder
```

Databases are under `noobia/common/private/staging/<their original path>`; everything else is at its original path. Restore into an
empty folder and copy back what you need. Never restore over a running Nexus.

Tests: `python3 -m unittest common/backup/test_nexus_backup.py`
