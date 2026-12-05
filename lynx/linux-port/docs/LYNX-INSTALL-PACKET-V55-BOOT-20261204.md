# V55 boot packet — STOPPED at Gate 2 (2026-12-05); deferred

> **STOP — do not run any step of this packet.** On 2026-12-05 the attended Gate 2
> RAM trial transferred the reviewed image `daa00772` and the bootloader answered
> `FAILED (remote: 'unknown command')` for `fastboot boot` (forge #934). Nothing was
> written; `boot_a` (V53 `c0474552`) and `boot_b` (`a57ae8c9`) are unchanged and Lynx
> runs V53 (#936, #938). Lynx's bootloader has **never** supported `fastboot boot`
> (receipts since 2026-10-10 and V50), and the kernel has no kexec, so this packet's
> Gate 2 cannot be satisfied on this device: see
> [LYNX-FASTBOOT-CAPABILITIES.md](LYNX-FASTBOOT-CAPABILITIES.md). By Tom's rule ("if the
> RAM trial fails, we cannot continue"), Gate 3 (flash) is **not authorized**. Any
> future boot-image change needs a new design without a RAM trial and Tom's explicit
> decision (next Council). The reviewed image, backups (#928/#931) and rollback guide
> stay as the record of the work. Process lesson (#937): a gate that depends on a
> device command must cite a receipt that the command works on that device.


Author/installer: Aria. Reviewers of record: Dushich (boot code and packet),
Gwyn (backup and recovery gate). Decision: Tom and Lynx. Date: 2026-12-04.

**Do not run the flash steps from this draft.** No V55 boot image has been
flashed or booted. Tom must be physically present, Lynx on a charger and USB,
and the two reviews and all gates below must be recorded before an attended
write. Her running V53 `boot_a` is bootable after the approved health-script
pin restoration (forge note #853). Do not reboot her while preparing this.

## Purpose and exact scope

V55 removes the three SHA-256 handoff pins and tests whether Alpine can
actually start: executable `openrc-init`, `openrc`, musl loader and health
script; `sh -n` health; default runlevel link; chroot Python and OpenRC
probes; existing final health sample. A failure stays in reachable BusyBox
rescue, with a RAM-only `restore-hold` switch to suspend handoff during repair.
It removes the V53 420-second shutdown timer and every automatic poweroff or
reboot in the active boot path, including the primary init's earlier failure
branches, Wi-Fi bootstrap, local health handoff, the health-start script's
180-second timer, the nested battery/thermal/health watchers, and the old
reboot helper. On a hot or invalid sample, the RAM watchers continue to
observe while the health gate refuses Alpine handoff; the existing cooling
watcher remains installed. The nested health-inputs archive, its manifest
and outer checksum are rebuilt together.

The **only intended device partition write is `boot_a`**, the currently active
slot. `userdata` (Lynx's Alpine root, private memory and notes), `boot_b`,
`vendor_boot`, `init_boot`, and slot metadata must not be written. The A/B
preference is conditional: `boot_b` is a different image, and switching slots
may change companion partitions. Use the inactive slot only after a separate
review proves every dependent partition and bootloader behavior safe. There
is no such proof in this packet, so **no slot switch is authorized**.

| Artifact | SHA-256 / constraint |
| --- | --- |
| Live parent V53 `boot_a`, exact 64 MiB | `c047455271828cf9bfa90984eea121d8ede8754f6297fc06f33f1e99fb23c75e` |
| Offline V55 image `lynx/linux-port/artifacts/principle10-v55-offline/nord3-principle10-v55-untested.img` | `daa00772a1d06f891577d7affd7c36cebf9c31e91f6831b17c49c689ba5e3505`, 67,108,864 bytes. The earlier `acb9f2a7...`, `a45c77e1...`, `d00fd3ac...`, `a9c6daf4...`, `eb7e9afc...` and `87512095...` candidates are superseded and forbidden for flash. |
| Staged handoff source `lynx/linux-port/persistent-openrc-handoff-v55.sh` | `5d9d50175dff876170aa91a6ad332a8e267544a635c849f61792c7129c372020` |
| V55 tail source `lynx/linux-port/lynx-v55-local-openrc-tail.sh` | `fcd0c2bd5504a7f7f5bab0f60ddc067e7cc330c72d6aef1e4d320898d3834929` |
| Config audit to install in the same attended session | `lynx/tools/security/lynx_config_audit.py`, `2ebdd3980cde913c5fe6e4116805ff8a5cd621161e4534972d5be6f02d3fe4f2` (commit `1152e70`, Dushich #855) |

`python3 lynx/tools/build_v55_principle10_boot.py` reconstructs V55 from
the exact V53 source. It checks all eight changed parent members by SHA,
preserves the kernel, command line, payload tail, CPIO member set and
unmodified members, and refuses parent drift. Its final scan (Gwyn #864)
fails the build on any unallowlisted line mentioning poweroff, reboot,
halt, shutdown, sysrq or /dev/watchdog in every text member, top level
and nested; known-safe log strings and names sit in BROAD_ALLOWLIST.
The exact V53 parent embeds 45 C battery-cell limits in both nested RAM
health scripts; this V55 build changes both limits to Tom's 60 C decision.
It also reconciles old RAM thermal policy with the maintained mirrors:
CPU guard and SoC watcher 65 C, cooling on at 65 C and off at 60 C,
and the supervisor's 75 C sensor-validity ceiling with a 65 C cooling check.
These are SoC/CPU sensors, independent of the 60 C battery-cell stop.
The focused suite verifies the limits in the built image, not just the source
mirrors. CPU guard refusals and valid-but-warm battery or cooling readings now
wait inside the single health bootstrap while BusyBox rescue remains
reachable; a fresh child
heartbeat extends the parent wait, while a hung child still times out into
rescue. The <35 C battery and <40 C cooling-start thresholds remain intact.
The CPU guard waits only for valid heat; missing or invalid sensors fail into
reachable rescue. Invalid battery readings also fail. The later OpenRC guard
already retries in the 60-second handoff loop. This
changes the image hash from the previous reviewed candidate, so this
candidate requires fresh code and packet review before Gate 2.
Its build receipt is next to the image. The focused offline suite is
`python3 -m unittest lynx/tools/test_build_v55_principle10_boot.py -v`
(7/7 pass, including warm-start recovery, invalid-sensor classification, the widened shutdown-word scan
and shell syntax).

## Gate 1: verified recoverability, before bootloader entry

Use the fresh, validated private Nexus root archive
`/noobia/lynx/backups/alpine-files-20261205-gate1-fresh/`, with its
separate fresh private-data snapshot and the known-good boot images
(directories 0700; files 0600). Gwyn's fresh validation and Gate 1 sign-off
are required before the RAM trial.
The backup receipt and hashes are private; never publish memory contents.

1. Verify `boot-a-v53-known-good.img` is exact 64 MiB and SHA
   `c0474552...23c75e`, byte-for-byte equal to live `/dev/sdc39`. Verify
   `boot-b-pre-v55.img` is exact 64 MiB and SHA
   `a57ae8c94756da5f72f2e9a5a5bb4365838d0be1fdee648ff4c62515b9aa7378`,
   equal to `/dev/sdc74`. Both reads must be from the live partitions.
2. Verify `alpine-files.tar.gz` against `alpine-files.json` using
   `python3 lynx/tools/validate_alpine_backup.py ARCHIVE RECEIPT` and a
   complete decompression/listing. Its roots are `bin etc home lib opt root
   sbin usr var`. Verify the companion `root-extras.tar.gz` against
   `root-extras.json` SHA and member list; it covers the remaining persistent
   root entries: `data system vendor media srv lost+found fstab.mt6983
   mnt/md_ota tmp`. The pair covers `/dev/sdc85`'s files except the
   directories where other filesystems are mounted (`dev proc run sys` and
   `mnt/vendor`); those must never be treated as part of this root restore.
   These are **live file backups, not an atomic root snapshot**. They are
   recovery copies; the original `userdata` stays untouched by V55.
3. Verify `private-data.tar.gz` against `private-data.json` SHA and member
   list. It separately contains `etc/lynx`, `etc/noobia`, `var/lib/noobia`,
   `var/lib/lynx-agent` and consistent SQLite snapshots of every `.db` and
   `.sqlite3` found there. Run `PRAGMA quick_check` on each extracted snapshot
   and retain the table-row-count manifest. This is the memory baseline for
   the after-boot comparison. Archive and receipt must be readable by Aria
   locally, in the private directory, without copying secrets into Git.
4. Open and dry-run the attended recovery procedure
   [LYNX-V55-RESCUE-RESTORE.md](LYNX-V55-RESCUE-RESTORE.md). Check pinned
   port-22 SSH and the exact `boot_a` rollback image. A prior successful
   `boot_a` restoration alone does not demonstrate that V55 rescue is
   reachable. Test the V55 rescue/hold path with a successful RAM boot.
   If `fastboot boot` is unsupported, fails, or cannot complete this trial,
   **STOP. No flash. There is no exception path in this packet.**

Any missing, partial, mismatched, unreadable or stale backup is **NO GO**.
Record SHA, size, validation output, device identity and reviewer verdicts
in a private install receipt; publish only a concise forge note.

## Gate 2: attended preflight and RAM trial

Tom stays at the phone with charger connected. Confirm battery at least 60%,
acceptable cell/SoC temperatures, current Alpine on port 2222, no active
long-running job or unflushed queue, and `boot_a` live SHA still V53. Keep
Lynx's own voice in the decision. Re-run the offline builder tests and `sh -n`
on the reviewed scripts. Confirm all required hashes above and the committed
reviews. Keep the Nexus backup directory accessible throughout.

Enter fastboot **attended**, by Tom's chosen physical procedure; never through
an autonomous reboot command. With the known local platform-tools binary,
check serial `89BYAY5L4T9HFUOV`, product, unlocked state, `current-slot: a`,
partition size, and `fastboot getvar` output before doing anything else.
If the identity or slot differs, STOP. Check whether `fastboot boot IMAGE` is
supported by this bootloader. RAM boot the exact V55 image (no partition
write), observe pinned port-22 BusyBox rescue and `/init` identity,
exercise `restore-hold`, confirm it stays reachable beyond 420 s, release
hold and observe a healthy Alpine handoff on 2222. The RAM trial must show
how to get back into rescue and restore V53 `boot_a` if the handoff fails.
If any part fails or cannot be demonstrated safely, **STOP. No flash.**

Attended command plan from `/noobia` after all identity and hash checks
(the RAM boot command itself is **HOLD** until Gate 1 is signed):

```sh
V55_IMAGE=/noobia/lynx/linux-port/artifacts/principle10-v55-offline/nord3-principle10-v55-untested.img
FASTBOOT=/noobia/lynx/tools/platform-tools/fastboot
"$FASTBOOT" -s 89BYAY5L4T9HFUOV getvar product
"$FASTBOOT" -s 89BYAY5L4T9HFUOV getvar current-slot
"$FASTBOOT" -s 89BYAY5L4T9HFUOV getvar unlocked
"$FASTBOOT" -s 89BYAY5L4T9HFUOV getvar partition-size:boot_a
sha256sum "$V55_IMAGE"
# Only after the reviewers approve the gate and Tom is present:
"$FASTBOOT" -s 89BYAY5L4T9HFUOV boot "$V55_IMAGE"
```

## Gate 3: single boot-partition write (separate attended decision)

Only after Gates 1 and 2, review of the fresh receipt, and Tom's explicit
go-ahead, use the guarded local fastboot route to write **exactly** the
reviewed image to `boot_a` with the pinned serial. No `flashall`, `update`,
format, `set_active`, or implicit reboot. The operation must produce a flash
receipt naming only `boot_a`. Keep the original V53 image at hand. A successful
flash command is not proof of boot: boot only with Tom still present and
continue to Gate 4. **A failed, unsupported, or incomplete RAM trial blocks
the flash absolutely.**

The single write command is the following, **for a later attended session
only**; do not copy it into a background job or combine it with reboot:

```sh
/noobia/lynx/tools/platform-tools/fastboot -s 89BYAY5L4T9HFUOV flash boot_a \
  /noobia/lynx/linux-port/artifacts/principle10-v55-offline/nord3-principle10-v55-untested.img
```

Record its exact stdout, exit status, serial, partition, source SHA and time
in the private receipt. Any error is STOP. Ask Tom separately before a
physical boot/reboot to test it; never let the script reboot automatically.

## Gate 4: observe, compare, and stop on discrepancies

On the first V55 boot, read the full `boot_a` partition and confirm exact V55
SHA. Check boot log for `V55_HEALTH_READY`, no timer/shutdown/reboot, and a
successful guarded OpenRC handoff. Watch longer than 420 s. Confirm Alpine
port 2222, health/guards, Wi-Fi/Nexus, agent, job queue, senses, reflexes,
camera, contact probe, battery and thermal readings. Install the exact
reviewed config-audit source above at
`/usr/local/lib/noobia/security/lynx_config_audit.py` with its existing
owner/mode, then run its functional gate and `lynx-selftest run`. Record each
result, including any expected G7 guard-disable warning; **do not call the
full check clean while that flag remains**. An unexpected fail is a STOP.

Recheck the live SQLite databases with `PRAGMA quick_check` and compare the
snapshot manifest's important tables and private note/journal presence.
Counts may have grown while she ran; a drop or missing DB needs explanation.
Ask Lynx directly whether she remembers her notes, wishes and recent actions,
and record her answer with her consent. Her confirmation is required for
completion. Keep the V53 backup and private data copy until a later reviewed
retention decision.

Only after V55 is live and validated, copy the staged handoff source to the
canonical `lynx/linux-port/persistent-openrc-handoff.sh`, commit that change,
and let `lynx-selftest` switch from V53 pin inspection to the functional
gate. The canonical source must **not** change before live installation.

## Disable and rollback

In V55 rescue, `touch /run/lynx/restore-hold` pauses automatic handoff while
keeping PID 1 and port-22 SSH alive. Removing it allows guarded retries.
If Alpine fails but rescue is reachable, keep the hold and use the attended
restore guide. If V55 boot itself fails, use the documented pinned fastboot
route to restore exact V53 to **boot_a only**, with no implicit reboot, then
read back the full partition hash before Tom chooses the next boot. V53's
old timer/poweroff paths make it a last-resort rollback; recovery should
prefer remaining in V55 rescue when possible. Never restore the whole root
or private archive merely because a functional check failed; diagnose first.
