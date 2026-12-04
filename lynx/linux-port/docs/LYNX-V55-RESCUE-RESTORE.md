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

If Tom and Aria choose the V53 rollback while the pinned port-22 rescue is
reachable, run this from Nexus Bash with `LYNX_RESCUE_SSH` set as above. It
transfers the image into RAM first; it never streams an unverified image
directly to the partition. Stop on any failed check. The `EXIT` trap attempts
to restore the partition's read-only state even if the write or read-back
fails; inspect that state before further action.

```sh
set -euo pipefail
V53_IMAGE=/noobia/lynx/backups/alpine-files-20261204-pre-v55/boot-a-v53-known-good.img
V53_SHA=c047455271828cf9bfa90984eea121d8ede8754f6297fc06f33f1e99fb23c75e
test "$(stat -c %s "$V53_IMAGE")" -eq 67108864
test "$(sha256sum "$V53_IMAGE" | cut -d ' ' -f 1)" = "$V53_SHA"
cat "$V53_IMAGE" | "${LYNX_RESCUE_SSH[@]}" \
  'umask 077; cat > /run/lynx/boot-a-v53-rollback.img'
"${LYNX_RESCUE_SSH[@]}" 'set -eu
  image=/run/lynx/boot-a-v53-rollback.img
  expected=c047455271828cf9bfa90984eea121d8ede8754f6297fc06f33f1e99fb23c75e
  test -e /run/lynx/restore-hold
  grep -qx "PARTNAME=boot_a" /sys/class/block/sdc39/uevent
  test "$(blockdev --getsize64 /dev/sdc39)" -eq 67108864
  test "$(wc -c < "$image")" -eq 67108864
  test "$(sha256sum "$image" | cut -d " " -f 1)" = "$expected"
  trap "blockdev --setro /dev/sdc39" EXIT
  blockdev --setrw /dev/sdc39
  dd if="$image" of=/dev/sdc39 bs=1048576 count=64
  sync
  test "$(sha256sum /dev/sdc39 | cut -d " " -f 1)" = "$expected"
  blockdev --setro /dev/sdc39
  trap - EXIT
  echo "boot_a full read-back SHA-256 verified; partition read-only"'
```

If V55 rescue cannot boot but the phone is in Fastboot, the attended
`boot_a`-only route is documented by the [V53 restoration incident](CAMERA-CTRL-CRASH-20261104.md)
and its [successful flash receipt](../../logs/v53-boot-a-trial-1793797077448410236/result.json).
That receipt used this pinned serial and partition. The command below uses
the **Nexus backup of the same V53 bytes**, verified against the live
partition at backup time. It does not reboot or switch slots. Tom must be
present; inspect the full `getvar` output and stop unless the serial is
`89BYAY5L4T9HFUOV`, product is `k6983v1_64`, unlocked is `yes`, current
slot is `a`, and `partition-size:boot_a` is `4000000` (hex, 64 MiB), as in
the [proven preflight receipt](../../logs/fastboot-preflight-1793797077487713739.json).
A flash `OKAY` alone does not prove the bytes persisted.

```sh
set -euo pipefail
FASTBOOT=/noobia/lynx/tools/platform-tools/fastboot
V53_IMAGE=/noobia/lynx/backups/alpine-files-20261204-pre-v55/boot-a-v53-known-good.img
V53_SHA=c047455271828cf9bfa90984eea121d8ede8754f6297fc06f33f1e99fb23c75e
test "$(stat -c %s "$V53_IMAGE")" -eq 67108864
test "$(sha256sum "$V53_IMAGE" | cut -d ' ' -f 1)" = "$V53_SHA"
sudo -n "$FASTBOOT" -s 89BYAY5L4T9HFUOV devices
sudo -n "$FASTBOOT" -s 89BYAY5L4T9HFUOV getvar product
sudo -n "$FASTBOOT" -s 89BYAY5L4T9HFUOV getvar unlocked
sudo -n "$FASTBOOT" -s 89BYAY5L4T9HFUOV getvar current-slot
sudo -n "$FASTBOOT" -s 89BYAY5L4T9HFUOV getvar partition-size:boot_a
# Stop here for Tom and Aria to inspect identity, slot, and size.
sudo -n "$FASTBOOT" -s 89BYAY5L4T9HFUOV flash boot_a "$V53_IMAGE"
```

After Tom chooses a separate physical boot procedure, verify the entire
partition through pinned SSH in whichever known environment becomes
reachable (port 22 rescue or port 2222 Alpine). Set the route explicitly,
then run the full read-back. If neither endpoint answers, stop; do not treat
the Fastboot `OKAY` as a read-back.

For BusyBox rescue, use:

```sh
LYNX_BOOT_SSH=("${LYNX_RESCUE_SSH[@]}")
```

For Alpine, use this route instead:

```sh
LYNX_BOOT_SSH=(ssh -p 2222 -T -o BatchMode=yes -o IdentitiesOnly=yes
  -o StrictHostKeyChecking=yes -o GlobalKnownHostsFile=/dev/null
  -o HostKeyAlias=lynx
  -o UserKnownHostsFile=/noobia/lynx/secrets/lynx_known_hosts
  -o ConnectTimeout=5 -i /noobia/lynx/secrets/nexus_lynx_ed25519
  root@192.168.100.107)
```

Then verify the full partition:

```sh
"${LYNX_BOOT_SSH[@]}" 'set -eu
  grep -qx "PARTNAME=boot_a" /sys/class/block/sdc39/uevent
  test "$(blockdev --getsize64 /dev/sdc39)" -eq 67108864
  test "$(sha256sum /dev/sdc39 | cut -d " " -f 1)" = c047455271828cf9bfa90984eea121d8ede8754f6297fc06f33f1e99fb23c75e
  echo "boot_a full read-back SHA-256 verified"'
```

If neither SSH endpoint is reachable, the flash remains **unverified**;
stop, preserve the receipts, and diagnose with Tom. Do not retry a boot
automatically.

If the BusyBox image itself cannot boot, this procedure cannot run; use the
attended Fastboot route above instead.
