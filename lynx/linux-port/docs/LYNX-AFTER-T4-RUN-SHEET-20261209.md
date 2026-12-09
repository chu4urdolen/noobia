# Lynx: run sheet after the 48-hour window (from Wed 2026-12-09 about 16:15)

Author: Gwyn, 2026-12-07. Banshee installs, Gwyn checks and talks to Tom, Dushich is the reviewer of record.
The packets hold the commands, hashes and rollbacks; this page holds only the order and the stop points.
**One change at a time. Verify it before the next. If one fails, roll it back and stop for the day.**

## Before anything

1. Tom says go. Ask Lynx too, and tell her what is planned.
2. Close T4: `lynx-selftest history` since 2026-12-07 16:15 shows no Lynx fault. Nexus power cut on 2026-12-07 (back
   18:11, #1076) and nights with Nexus off are environment outages: the timer did not run, so they are gaps, not passes.
   Tom decides whether the hours we really watched are enough.
3. Lynx on the wall charger, at 60 % or more, self-test without a fail.
4. Fresh private backup: `python3 lynx/tools/backup_private_data.py --out /noobia/lynx/backups/private-pre-packets-<time>`.
5. Every packet has Dushich's APPROVE for the exact commit. Compare the hashes again on the day.

## Day 1: small installs, then one ordinary restart

**State 2026-12-09 20:20: Day 1 done.** 1, 4, 5 on the night of the 8th; the restart (6) at 19:35 proved the display script; 2 (clock, revision 2)
and 3 (Volume Down) by Banshee at 20:13 (#1159). The next ordinary start proves lynx-rtc and lynx-keys at boot. Then the T4 run.

| Order | Packet | Tom needed | State |
|---|---|---|---|
| 1 | `archive/LYNX-INSTALL-PACKET-DISPLAY-ORDER-AND-REPLIES-20261207.md`, part A only (the worker is already newer) | no | INSTALLED night of the 8th; the 19:35 restart proved the display script |
| 2 | `archive/LYNX-ITEM11-RTC-MT6685-PACKET-20261207.md` (hardware clock, revision 2) | no | INSTALLED 20:13 (#1159), clock = Nexus to the second |
| 3 | `archive/LYNX-ITEM13-KEYS-PACKET-20261207.md` (Volume Down only) | yes, one short press | INSTALLED 20:13 (#1159) with Tom's press |
| 4 | `archive/LYNX-INSTALL-PACKET-HEAT-LIMITS-20261208.md` (Tom's limits for her thinking; settings only) | no | INSTALLED night of the 8th |
| 5 | `archive/LYNX-INSTALL-PACKET-WIFI-NO-DATA-20261208.md` | at home | INSTALLED night of the 8th |
| 6 | One ordinary restart, with Tom's and Lynx's yes | yes, nearby | **REMAINS** - the next ordinary start proves lynx-rtc and lynx-keys at boot |

After the restart, check: V55w hash; Alpine within 10 minutes; no "lynx-display failed to start" in
`/run/lynx/openrc-pid1-stderr.log`; `/run/lynx/rtc.state` (a skip with `charger_bootmode` is correct, not a fault);
no unexpected stop in fastboot (spec item 31); self-test; her memory compared with the backup.

## Later, each on its own day

| Day | Packet | Tom needed |
|---|---|---|
| 2 | `LYNX-ITEM10-USB-RESCUE-PACKET-20261207.md`, phase 1 | yes: cable to Nexus, then wall charger, charging checked on both |
| 3 | `LYNX-INSTALL-PACKET-BLUETOOTH-SERVICE-20261207.md` | at home |
| 4 | `LYNX-ITEM16-GNSS-MODULES-PACKET-20261207.md`, phase 1; the outdoor fix is a separate trip | at home, then outdoors |

Nothing from days 2 to 4 is enabled at boot on its trial day.

## Not in this plan

- `mtk-pmic-keys.ko` (Power, Volume Up): withheld, it rewrites the hold-to-restart setting (#1073).
- Removing `/etc/lynx/power-thermal-guard.disable`: it stays, see the heat-limits packet.
- The old replies for Aigel: ask Lynx. Nothing is deleted.
