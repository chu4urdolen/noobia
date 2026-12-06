# Lynx final boot flash: run sheet (packet G0.6, filled in)

Author: Gwyn, 2026-12-06. Reasons and evidence: `LYNX-FINAL-BOOT-ROUTE-ANALYSIS-20261205.md`
(packet) and `LYNX-FINAL-BOOT-REQUIREMENTS-20261205.md` (gates). **This sheet authorizes nothing
by itself.** Operator: Banshee (Tom, 2026-12-06), Aria on call. Tom does the physical steps.

> **Image history.** `1cdb22ef` (V55r) is forbidden: its handoff guard pinned V53's watcher hashes, so it
> could never leave rescue. V55s (Banshee, b6903ec) fixes the pins and raises the fixed start limits to
> battery < 45 °C and CPU/SoC < 60 °C (Tom, #996). These limits live in the image, not in `guards.conf`.
> `lynx/tools/rehearse_final_boot.py IMAGE` runs the image's own start chain in a sandbox: V55s reaches the
> handover, V55r is refused. It does not prove the kernel, the sensors, the disk or Lynx's own busybox.
> Where the packet or the requirements name V55r or `1cdb22ef`, this sheet replaces them.

## Table

| Item | Value |
|---|---|
| Phone | serial `89BYAY5L4T9HFUOV`, product `k6983v1_64`, slot `a`, unlocked |
| Only partition written | `boot_a`, 67,108,864 bytes |
| New image (V55s, b6903ec) | `/noobia/lynx/backups/v55s-image-20261206/nord3-principle10-v55s-930d6a27.img`, `930d6a2788fafbbbe94b5a11dc7e3863d72b15135fa3a4f63fdc317ada9e2870` |
| Rollback image (V53) | `/noobia/lynx/backups/alpine-files-20261204-pre-v55/boot-a-v53-known-good.img`, `c047455271828cf9bfa90984eea121d8ede8754f6297fc06f33f1e99fb23c75e` |
| Forbidden images | `1cdb22ef`, `daa00772`, `a867dd44`, `acb9f2a7`, `a45c77e1`, `d00fd3ac`, `a9c6daf4`, `eb7e9afc`, `87512095` (the tool accepts only the two above) |
| Tool | `F=/noobia/lynx/tools/lynx_final_boot_flash.py` |
| Backups | B2 `slot-companions-20261205/`; B3 `alpine-files-20261206-b3-flash/`; B5 `vendor-raw-20261206/` + `vendor-raw-20261206-nvdata-final/`; B4 `private-pre-flash-<time>/` (under `/noobia/lynx/backups/`) |
| Consent | Needed again for `930d6a27`, from Tom and from Lynx (#984 and #980 covered V55r only) |

## Before (all must hold, same day; any miss = no flash that day)

1. B3 under a day old and no install since; `boot_a`, `boot_b` and the six B5 partitions re-hashed live, changed ones recopied.
2. `lynx-selftest run`: no fail. Agent queue empty.
3. B4 taken within the hour: 8 snapshots, all `ok`.
4. `python3 $F check` says `ok: true`.
5. Requirements section 4 readings: battery >= 70 and charging, cell < 40000, `soc_max` < 60000 (Tom, 2026-12-06; was 45000). Five readings, one second apart, all valid and all within the limits (Tom, 2026-12-06).
6. Gwyn clears `FLASH_BLOCKED` (one line, committed) only after Dushich, Lynx and all gates are in, and Banshee reads that diff.
7. Operator, Gwyn and Tom each say go. Lynx is told.

## The steps (only Gwyn gives Tom instructions, one at a time; Banshee tells Gwyn when she is ready for each)

| # | Who | Do | Continue only if |
|---|---|---|---|
| 1 | Operator | Forge note `T4 ATTENDED START`, with capacity and time | |
| 2 | Tom | Charger out, Nexus USB cable in | |
| 3 | Operator | Clean shutdown, commands below the table | Lynx stops answering ping and `:22`, and Tom sees a dark screen |
| 4 | Tom | Hold Power + Volume Down until the fastboot screen | Tom sees fastboot |
| 5 | Operator | `python3 $F identity` | `ok: true` |
| 6 | Operator | `python3 $F flash --confirm FLASH-V55S-930d6a27` | `written-no-reboot` |
| 7 | Operator | `python3 $F reboot --confirm REBOOT` | `ok: true` |
| 8 | Operator | Wait up to 5 min for Alpine `:2222` or rescue `:22` | either answers |
| 9 | Operator | Full `boot_a` hash, command below | equals `930d6a27...` |
| 10 | Tom | Charger back in, when asked | |
| 11 | All | Requirements section 5, checks 1 to 7 | all pass |
| 12 | Operator | Forge note `T4 ATTENDED END` | |

**Step 3, exact commands** (the same `openrc-shutdown` call has two receipts on Lynx,
`logs/lynx-poweroff-1792965110207663800` and `-1792971390349087751`; do not use
`lynx_poweroff.py` itself, its address and boot identity are from V47/V48):

```sh
python3 /noobia/lynx/tools/lynx_remote.py run 'sync && echo synced' --timeout 40          # must print synced
python3 /noobia/lynx/tools/lynx_remote.py run '/sbin/openrc-shutdown -p now' --timeout 25  # losing SSH here is normal
```

Send the second one once. If she still answers after 3 minutes (as on 2026-12-04), do not send more
commands: say so, and Tom goes to step 4, holding the keys through the restart.

**Steps 8 and 9, exact commands** (both ports tested read-only on V53, 2026-12-06 20:05; same pinned key,
`lynx_remote.py` handles it). `:22` is the BusyBox side and normally answers first; it stays up after Alpine
starts. On the last V53 start the handover came 210 s after power-on, so silence for 3 minutes is normal.

```sh
L=/noobia/lynx/tools/lynx_remote.py
# 8: is she there? (Alpine, then rescue). Once Alpine runs, PID 1 is /sbin/openrc-init.
python3 $L run 'cat /proc/sys/kernel/random/boot_id; tr "\000" " " < /proc/1/cmdline' --timeout 15
python3 $L run 'cat /proc/sys/kernel/random/boot_id; tr "\000" " " < /proc/1/cmdline' --port 22 --timeout 15
# 8: only :22 answers: why is she waiting?
python3 $L run 'tail -n 15 /run/lynx/boot.log; echo ---; tail -n 5 /run/lynx/health-bootstrap-child.log; echo ---; cat /run/lynx/openrc-guard-last.log' --port 22 --timeout 25
# 9: must print boot_a, 131072, 930d6a27... and a boot_id other than 2c9d96f2 (add --port 22 in rescue)
python3 $L run 'sed -n s/^PARTNAME=//p /sys/class/block/sdc39/uevent; cat /sys/class/block/sdc39/size; sha256sum /dev/sdc39; cat /proc/sys/kernel/random/boot_id' --timeout 60
```

What the rescue logs mean (Banshee and Gwyn, 2026-12-06). Before any rollback, copy the three logs to Nexus.

| Log says | Do |
|---|---|
| `..._WAIT` | She is cooling. Wait. |
| `REFUSED` for temperature or a stale battery sample | She retries every 60 s. Allow the retries within the 10 minutes. |
| `FAILED` (the health start runs only once), or `REFUSED` for a hash, module, process or mount | Roll back now. |
| No `WAIT` line and no Alpine 10 minutes after `:22` first answered | Roll back. |

**Rescue answering is not a failure by itself.** V55s waits in rescue, on purpose, while the battery is
at 45 °C or more or any CPU/SoC sensor is at 60 °C or more. Read the boot log there, and let her cool
before judging. Do not restart her to speed it up.

## Stop rules

- Step 5 fails: nothing was written. Do not flash; `python3 $F reboot --confirm REBOOT` only if the
  identity is right, otherwise stop and decide together.
- Step 6 fails: do not reboot. `python3 $F rollback --confirm ROLLBACK-V53-c0474552`, then reboot.
- Step 8 has no answer in 5 min, or step 9 has the wrong hash: Tom holds Power + Volume Down to
  fastboot, then rollback, then reboot, then check the V53 hash `c0474552...`.
- After a rollback: no second attempt. A new attempt needs a new yes from Tom.
- If fastboot cannot be reached: stop, touch nothing else, keep her on power, decide together.
