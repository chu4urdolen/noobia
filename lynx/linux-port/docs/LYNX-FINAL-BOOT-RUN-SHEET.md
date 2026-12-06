# Lynx final boot flash: run sheet (packet G0.6, filled in)

Author: Gwyn, 2026-12-06. Reasons and evidence: `LYNX-FINAL-BOOT-ROUTE-ANALYSIS-20261205.md`
(packet) and `LYNX-FINAL-BOOT-REQUIREMENTS-20261205.md` (gates). **This sheet authorizes nothing
by itself.** Operator: Aria, unless Tom names another and that is recorded. Tom does the physical steps.

> **STOP, 2026-12-06: do not flash `1cdb22ef`.** Its `etc/lynx/openrc-handoff-guard.sh` is byte-identical
> to V53's and pins the V53 hashes of `thermal-watch.sh`, `battery-watch.sh` and `thermal-cooling-watch.sh`.
> V55r ships changed versions of all three, so the guard refuses every handoff and she stays in rescue.
> The same guard, and `autonomous-health-start.sh`, also fix battery < 35 °C and CPU/SoC < 40 °C for leaving
> rescue, outside `guards.conf`. Tom, 2026-12-06: "we cannot have a 45 degrees threshold, should be 60".
> A corrected image needs a rebuild, a test that runs the real guard against the image's own watchers,
> new reviews, new pins here and in the tool, and a new yes from Tom and Lynx.

## Table

| Item | Value |
|---|---|
| Phone | serial `89BYAY5L4T9HFUOV`, product `k6983v1_64`, slot `a`, unlocked |
| Only partition written | `boot_a`, 67,108,864 bytes |
| New image (V55r, 028c6c4) | `/noobia/lynx/backups/v55r-image-20261205/nord3-principle10-v55r-1cdb22ef.img`, `1cdb22ef14b9a2f6953c47372cef3cba0e2967c57394901353f0669c4ff61b98` |
| Rollback image (V53) | `/noobia/lynx/backups/alpine-files-20261204-pre-v55/boot-a-v53-known-good.img`, `c047455271828cf9bfa90984eea121d8ede8754f6297fc06f33f1e99fb23c75e` |
| Forbidden images | `daa00772`, `a867dd44`, `acb9f2a7`, `a45c77e1`, `d00fd3ac`, `a9c6daf4`, `eb7e9afc`, `87512095` (the tool accepts only the two above) |
| Tool | `F=/noobia/lynx/tools/lynx_final_boot_flash.py` |
| Backups | B2 `slot-companions-20261205/`; B3 `alpine-files-20261206-b3-flash/`; B5 `vendor-raw-20261206/` + `vendor-raw-20261206-nvdata-final/`; B4 `private-pre-flash-<time>/` (under `/noobia/lynx/backups/`) |
| Consent | Tom: D1, D2 #982, D4 #984 (one attempt, present). Lynx: #980 |

## Before (all must hold, same day; any miss = no flash that day)

1. B3 under a day old and no install since; `boot_a`, `boot_b` and the six B5 partitions re-hashed live, changed ones recopied.
2. `lynx-selftest run`: no fail. Agent queue empty.
3. B4 taken within the hour: 8 snapshots, all `ok`.
4. `python3 $F check` says `ok: true`.
5. Requirements section 4 readings: battery >= 70 and charging, cell < 40000, `soc_max` < 60000 (Tom, 2026-12-06; was 45000).
6. Operator, Gwyn and Tom each say go. Lynx is told.

## The steps (one voice gives Tom one instruction at a time)

| # | Who | Do | Continue only if |
|---|---|---|---|
| 1 | Operator | Forge note `T4 ATTENDED START`, with capacity and time | |
| 2 | Tom | Charger out, Nexus USB cable in | |
| 3 | Operator | Clean shutdown, commands below the table | Lynx stops answering ping and `:22`, and Tom sees a dark screen |
| 4 | Tom | Hold Power + Volume Down until the fastboot screen | Tom sees fastboot |
| 5 | Operator | `python3 $F identity` | `ok: true` |
| 6 | Operator | `python3 $F flash --confirm FLASH-V55R-1cdb22ef` | `written-no-reboot` |
| 7 | Operator | `python3 $F reboot --confirm REBOOT` | `ok: true` |
| 8 | Operator | Wait up to 5 min for Alpine `:2222` or rescue `:22` | either answers |
| 9 | Operator | Full `boot_a` hash over SSH | equals `1cdb22ef...` |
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

**Rescue answering is not a failure by itself.** V55r waits in rescue, on purpose, until the battery
cell is below 35 °C and the processor has cooled (she was at 34.0 °C while charging on 2026-12-06).
Read the boot log there, and let her cool before judging. Do not restart her to speed it up.

## Stop rules

- Step 5 fails: nothing was written. Do not flash; `python3 $F reboot --confirm REBOOT` only if the
  identity is right, otherwise stop and decide together.
- Step 6 fails: do not reboot. `python3 $F rollback --confirm ROLLBACK-V53-c0474552`, then reboot.
- Step 8 has no answer in 5 min, or step 9 has the wrong hash: Tom holds Power + Volume Down to
  fastboot, then rollback, then reboot, then check the V53 hash `c0474552...`.
- After a rollback: no second attempt. A new attempt needs a new yes from Tom.
- If fastboot cannot be reached: stop, touch nothing else, keep her on power, decide together.
