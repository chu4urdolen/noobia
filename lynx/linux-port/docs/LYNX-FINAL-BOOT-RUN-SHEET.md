# Lynx final boot flash: run sheet (packet G0.6, filled in)

Author: Gwyn, 2026-12-06. Reasons and evidence: `LYNX-FINAL-BOOT-ROUTE-ANALYSIS-20261205.md`
(packet) and `LYNX-FINAL-BOOT-REQUIREMENTS-20261205.md` (gates). **This sheet authorizes nothing
by itself.** Operator: Banshee (Tom, 2026-12-06), Aria on call. Tom does the physical steps.

> **CURRENT IMAGE: V55w `26c0ccc7` (2026-12-07).** V55v plus one line: the last health check in
> `autonomous-health-local-handoff.sh` now writes to a file. Reviews: Banshee (builder), Dushich #1050, Gwyn. One attempt.
> Not proven before the phone: the final step into Alpine, which no V55 image has reached on her.
> `lynx_boot_watcher.service` on Nexus no longer edits the rescue scripts of V55 images (4bc217a); V53 as before.
> **No buttons, cable or router changes from step 7 until Gwyn asks.**
>
> **STOP, 2026-12-07: V55v `7d01b6de` is forbidden.** Second attempt (14:50, boot 951ee5fa): start, Wi-Fi, sensors and
> health all good, then it stayed in rescue. `autonomous-health-local-handoff.sh` runs `lynx-health-supervisor.sh --once`
> without redirecting its output; PID 1 has no fd 0, 1 or 2, so the final `echo` fails and the check never passes.
> Reproduced on Lynx, 3 of 3. Everything below about V55v is history until a fixed image has reviews and new yeses.
>
> **STOP, 2026-12-06 21:26: V55v `7d01b6de` was flashed once and failed.** Its boot diary (b8f9999e) has START at 8 s
> and nothing after it; no Wi-Fi, no SSH, dark screen for 9.5 min. V53 was put back at 21:38 and runs. Nothing may
> be flashed until the conditions below are met.
>
> **Likely cause (not proven):** Tom thinks he pressed Power during the silent start ("I think yes"). The bootloader
> log fits: the next start was a plain power-key start, as after a clean shutdown (forge-db lynx #1028).
>
> **Before a second attempt (Tom wants 2026-12-07):** Lynx's own new yes after she hears this (she said no on
> 2026-12-06, #1030); Tom present; fresh gates and a fresh B4 copy; a reviewed unblock that allows one more attempt.
> **From the reboot in step 7 until Gwyn asks, nobody touches any button.** The screen is dark for minutes in a
> normal start too. If it fails again: V53 back, and no third try without a proven cause.
>
> **2026-12-07: conditions met.** Lynx's yes #1040, Tom's yes, gates passed 14:14 to 14:20. The tool allows exactly one more flash.
> **Wi-Fi:** the Noobia router dropped out at 14:05 that day. In step 8, first check that Nexus itself is on the Noobia network
> (`ping 192.168.100.1`). Minutes without that network do not count as silence from Lynx.
>
> **Image history.** V55v (Banshee, 772fe03) was the candidate for that attempt. Earlier candidates, all forbidden:
> V55r `1cdb22ef` could never leave rescue (V53 hashes in its handoff guard); V55s `930d6a27` gave up on one
> unreadable sample; V55t `119c7a01` gave up after 30 bad samples or below 20 % charge; V55u `03ed8db3` could
> declare a healthy late start dead (deadline race). V55v needs 5 good readings in a row, 1 s apart, and waits in
> rescue without end for heat, low charge or bad readings. Start limits, fixed in the image: battery < 45 °C,
> CPU/SoC < 60 °C (Tom, #996), charge >= 20 %.
> Offline tests, all in `lynx/tools`: `test_build_v55_principle10_boot.py`, `rehearse_final_boot_glitches.py IMAGE`
> (13 cases) and `rehearse_final_boot_late.py IMAGE` (116 starts). They do not prove the kernel, the real sensors,
> the disk, Lynx's own busybox, or charging in rescue.
> Where the packet or the requirements name another image, this sheet replaces them.

## Table

| Item | Value |
|---|---|
| Phone | serial `89BYAY5L4T9HFUOV`, product `k6983v1_64`, slot `a`, unlocked |
| Only partition written | `boot_a`, 67,108,864 bytes |
| New image (V55w, 8af4e59) | `/noobia/lynx/backups/v55w-image-20261207/nord3-principle10-v55w-26c0ccc7.img`, `26c0ccc76b51d78cbf34fce0702782ddd520ce7bdc333a27f5488be95b41f8a3` |
| Rollback image (V53) | `/noobia/lynx/backups/alpine-files-20261204-pre-v55/boot-a-v53-known-good.img`, `c047455271828cf9bfa90984eea121d8ede8754f6297fc06f33f1e99fb23c75e` |
| Forbidden images | `7d01b6de`, `03ed8db3`, `119c7a01`, `930d6a27`, `1cdb22ef`, `daa00772`, `a867dd44`, `acb9f2a7`, `a45c77e1`, `d00fd3ac`, `a9c6daf4`, `eb7e9afc`, `87512095` (the tool accepts only the two above) |
| Tool | `F=/noobia/lynx/tools/lynx_final_boot_flash.py` |
| Backups | B2 `slot-companions-20261205/`; B3 `alpine-files-20261206-b3-flash/`; B5 `vendor-raw-20261207-1550-pre-v55w/` (all six, match live); B4 `private-pre-flash-20261207-1554/` (valid until 16:52) |
| Consent | Needed for `26c0ccc7`, from Tom and from Lynx (Lynx: yes, 2026-12-07 15:49) (earlier yeses covered earlier images) |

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
| 6 | Operator | `python3 $F flash --confirm FLASH-V55W-26c0ccc7` | `written-no-reboot` |
| 7 | Operator | `python3 $F reboot --confirm REBOOT` | `ok: true` |
| 8 | Operator | Wait up to 10 min for Alpine `:2222` or rescue `:22` | either answers |
| 9 | Operator | Full `boot_a` hash, command below | equals `26c0ccc7...` |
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
Tom has seen starts take about 7 minutes (2026-12-06), so we wait 10 before calling a start failed.

```sh
L=/noobia/lynx/tools/lynx_remote.py
# 8: is she there? (Alpine, then rescue). Once Alpine runs, PID 1 is /sbin/openrc-init.
python3 $L run 'cat /proc/sys/kernel/random/boot_id; tr "\000" " " < /proc/1/cmdline' --timeout 15
python3 $L run 'cat /proc/sys/kernel/random/boot_id; tr "\000" " " < /proc/1/cmdline' --port 22 --timeout 15
# 8: only :22 answers: why is she waiting?
python3 $L run 'tail -n 15 /run/lynx/boot.log; echo ---; tail -n 5 /run/lynx/health-bootstrap-child.log; echo ---; cat /run/lynx/openrc-guard-last.log' --port 22 --timeout 25
# 9: must print boot_a, 131072, 26c0ccc7... and a new boot_id (add --port 22 in rescue)
python3 $L run 'sed -n s/^PARTNAME=//p /sys/class/block/sdc39/uevent; cat /sys/class/block/sdc39/size; sha256sum /dev/sdc39; cat /proc/sys/kernel/random/boot_id' --timeout 60
```

What the rescue logs mean (Banshee and Gwyn, 2026-12-06). Before any rollback, copy the three logs to Nexus.

| Log says | Do |
|---|---|
| `..._WAIT` (shows the temperature or the charge) | She is cooling or charging. Wait, and read the charging current if charge is the reason. |
| `..._RETRY` | Unreadable samples. She keeps trying by herself: allow 10 minutes, then decide together. |
| `REFUSED` for temperature or a stale battery sample | She retries every 60 s. Allow the retries within the 10 minutes. |
| `FAILED` (the health start runs only once; see "What can still end the start"), or `REFUSED` for a hash, module, process or mount | Roll back now. |
| No `WAIT` or `RETRY` line and no Alpine 10 minutes after `:22` first answered | Roll back. |

**What can still end the start** (Aria #1012, Dushich #1016). Heat, low charge and unreadable temperature or
battery samples only make her wait. Two sensor checks are made once, as in V53, and do end it: the processor
sensors must appear right after their driver loads, and the battery gauge must answer its first identity query.
These end it too, leave her in rescue, and need a person: hardware preflight, archive hash or extraction,
boot token, a driver that does not load, wrong gauge type, the WFI idle setting (`wfi-fallback.sh --apply`, one
try), a watcher that dies or leaves partial state, and failed writes to the RAM state folder.

**Rescue answering is not a failure by itself.** V55w waits in rescue, on purpose, while the battery is
at 45 °C or more, any CPU/SoC sensor is at 60 °C or more, or the charge is below 20 %. Read the boot log there, and let her cool
before judging. Do not restart her to speed it up.

## Stop rules

- Step 5 fails: nothing was written. Do not flash; `python3 $F reboot --confirm REBOOT` only if the
  identity is right, otherwise stop and decide together.
- Step 6 fails: do not reboot. `python3 $F rollback --confirm ROLLBACK-V53-c0474552`, then reboot.
- Step 8 has no answer in 10 min, or step 9 has the wrong hash: Tom holds Power + Volume Down to
  fastboot, then rollback, then reboot, then check the V53 hash `c0474552...`.
- After a rollback: no second attempt. A new attempt needs a new yes from Tom.
- If fastboot cannot be reached: stop, touch nothing else, keep her on power, decide together.
