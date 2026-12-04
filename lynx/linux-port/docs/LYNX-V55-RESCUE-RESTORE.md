# Lynx V55 recovery from BusyBox rescue

This procedure is for an **attended recovery**, after the V55 boot image is
installed and Lynx is already in its BusyBox rescue on port 22. It does not
authorize a reboot, flash, partition format, or live restore. Tom and Aria
decide which step to run after inspecting the failure. Keep Lynx charging and
on USB. Never use an automatic poweroff or reboot to test recovery.

## Backups on Nexus

Private directory: `/noobia/lynx/backups/alpine-files-20261204-pre-v55/`
(0700; all artifacts 0600). It contains:

- `boot-a-v53-known-good.img`: the exact 67,108,864-byte live V53 `boot_a`
  image, SHA-256 `c047455271828cf9bfa90984eea121d8ede8754f6297fc06f33f1e99fb23c75e`.
  This is the currently tested boot image; it still has the old poweroff
  behavior, so prefer a subsequently verified V55 backup when available.
- `alpine-files.tar.gz` and `alpine-files.json`: file-level copy of Lynx's
  Alpine root (`bin etc home lib opt root sbin usr var`), made over pinned
  SSH by `lynx/tools/backup_alpine_files.py`. The receipt records the boot
  identity, root device, member count, and SHA-256. It includes private data.
  It is a live filesystem backup, **not an atomic snapshot**; preserve the
  original filesystem until the restore has been verified.
- `root-extras.tar.gz` and `root-extras.json`: the remaining persistent root
  entries (`data system vendor media srv lost+found fstab.mt6983 mnt/md_ota
  tmp`), with hash and member-count receipt. The two archives together cover
  the root's files, excluding only live mountpoints for other filesystems.
- `private-data.tar.gz` and `private-data.json`: a separate private copy of
  `etc/lynx`, `etc/noobia`, `var/lib/noobia`, `var/lib/lynx-agent`, plus
  consistent SQLite snapshots and a table-count manifest. Validate its
  archive SHA and each snapshot's `PRAGMA quick_check` before relying on it.
- `boot-b-pre-v55.img`: exact 64 MiB image of `boot_b` before V55, SHA-256
  `a57ae8c94756da5f72f2e9a5a5bb4365838d0be1fdee648ff4c62515b9aa7378`.

Before use, on Nexus:

```sh
cd /noobia
sha256sum lynx/backups/alpine-files-20261204-pre-v55/boot-a-v53-known-good.img
sha256sum lynx/backups/alpine-files-20261204-pre-v55/boot-b-pre-v55.img
python3 lynx/tools/validate_alpine_backup.py \
  lynx/backups/alpine-files-20261204-pre-v55/alpine-files.tar.gz \
  lynx/backups/alpine-files-20261204-pre-v55/alpine-files.json
# Also verify root-extras.tar.gz and private-data.tar.gz against their
# JSON receipts and list their members completely before any restoration.
```

## Rescue identity and hold

Only use port 22 after confirming the pinned `lynx` host key. Port 2222 is
Alpine, so it is the wrong environment for these steps. On Nexus Bash:

```sh
LYNX_RESCUE_SSH=(ssh -p 22 -T -o BatchMode=yes -o IdentitiesOnly=yes \
  -o StrictHostKeyChecking=yes -o GlobalKnownHostsFile=/dev/null \
  -o HostKeyAlias=lynx \
  -o UserKnownHostsFile=/noobia/lynx/secrets/lynx_known_hosts \
  -o ConnectTimeout=5 -i /noobia/lynx/secrets/nexus_lynx_ed25519 \
  root@192.168.100.107)
"${LYNX_RESCUE_SSH[@]}" 'cat /proc/sys/kernel/random/boot_id; readlink /proc/1/exe; sha256sum /init /bin/busybox; cat /run/lynx/boot.log | tail -15'
```

The PID 1 executable must be `/bin/busybox`, and `/init` must match the
reviewed V55 receipt. If either identity check fails, stop and investigate.
Create the RAM-only hold **before touching the root partition**:

```sh
"${LYNX_RESCUE_SSH[@]}" 'touch /run/lynx/restore-hold; test -e /run/lynx/restore-hold'
```

V55's tail checks this flag before each handoff attempt. With it present,
PID 1 stays in BusyBox rescue while the root is repaired. Keep the SSH
session open and watch `/run/lynx/boot.log`.

## Restore Alpine files

Confirm `PARTNAME=userdata`, the expected 466026432-sector size, and
`LABEL=LYNXROOT`, `UUID=13dc3665-b062-405e-b674-ceae8972fc0f`, `TYPE=ext4`
on `/dev/sdc85`. If the handoff left that device mounted at
`/run/lynx/persistent-alpine`, unmount its `run`, `dev`, `sys`, `proc` binds
and then the root mount while the hold is in place. Stop if any mount is
busy; do not force it. Never extract into `/` (that is the BusyBox ramdisk).

With the device unmounted, create `/run/lynx/restore-root` mode 0700 and
mount `/dev/sdc85` there `-t ext4 -o rw`. Check its `etc/alpine-release`
and available space. Do not format the partition. Then, on Nexus, stream
the verified archive through the pinned SSH route:

```sh
set -o pipefail
gzip -dc /noobia/lynx/backups/alpine-files-20261204-pre-v55/alpine-files.tar.gz |
  "${LYNX_RESCUE_SSH[@]}" 'cd /run/lynx/restore-root && /bin/busybox tar -xf -'
# Only if the extra root entries need recovery, restore root-extras.tar.gz
# with the same pinned SSH command while the root is mounted here.
```

BusyBox `tar` restores ownership and modes by default when run as root;
its `-o` switch would suppress ownership restoration, so **do not use `-o`**.
Verify the restored `/etc/init.d/lynx-health` is executable, passes
`/bin/busybox sh -n`, and its default runlevel link exists. Check the
supervisor symlink, `guards.conf` battery stop 60000, private notes, and
agent queue before resuming. Run `sync`, unmount `/run/lynx/restore-root`,
and confirm `/dev/sdc85` is no longer mounted. Only then remove
`/run/lynx/restore-hold` to let V55 retry the handoff. Watch the boot log,
Alpine SSH on 2222, and the Nexus self-test. A refusal keeps rescue alive.

The archive overlays files; it does not delete files created after the
backup. If that distinction matters for the failure, plan a separate
staged restore and review it before writing.

## Restore the boot image, only if needed

This is a distinct, attended physical-device action. In BusyBox rescue,
`boot_a` is `/dev/sdc39` (verify `PARTNAME=boot_a` and 67,108,864 bytes
from `/sys/class/block/sdc39/uevent` and `blockdev`). The boot script sets
that partition read-only. To restore a reviewed image, first transfer it
into a RAM file under `/run/lynx/`, verify its SHA-256 there, switch
`/dev/sdc39` writable, write the exact 64 MiB image, `sync`, read back the
entire partition and verify the same hash, then switch it read-only again.
Keep the RAM rescue running throughout. **Do not reboot as a verification
shortcut.** The V53 backup is a last-resort rollback because its old tail
has autonomous poweroffs; the safer target after V55 is validated is a
verified copy of V55 itself.

If the BusyBox image itself cannot boot, this procedure cannot run; use the
known-good Nexus image through the already documented, attended fastboot
recovery route instead.
