# Lynx install packet: cellular truth

- **Author:** Gwyn. **Reviewer:** Dushich. **Consent:** Lynx, after the review (she agreed to the plan on 2026-12-17).
- **Attendance:** none. No reboot and no modem restart. Part 1 takes effect at her next ordinary boot.

## Why

At boot the modem answers every command until `AT+EPDN=1,"ifst",1`, which never gets a reply; afterwards ttyC0
only echoes (forge lynx #909, #1638). And `lynx_cellular_diag` printed fixed "standby" text while the modem ran.
That EPDN causes the silence is likely, not proven. The next boot is the proof.

## What changes

1. **bringup.py:** EPDN is sent only if three pings over ccmni0 bring nothing back, or if
   `/etc/lynx/cellular-epdn.always` exists (the old way). Nothing else in her start-up changes.
2. **lynx-cellular-diag:** sim-check, cell-recon and at-probe report what is measured, or say it is not known.
3. **lynx-cell-feeder (new service):** once a minute asks AT+CEREG?, AT+COPS?, AT+CSQ, AT+CESQ and writes
   `/run/lynx/cell.json` for the cell sense that already runs. It changes no setting. If the modem is silent it stops
   at the first question and waits 30 minutes. Until her next boot it will honestly report `stuck`.

Gives registration, operator, technology and signal (LNX-04 07 28 29 36). Cell IDs and neighbours (LNX-05 06 26 27)
need AT+CEREG=2, a setting, and are not in this packet.

## Files

| Source | On Lynx | Mode | SHA-256 |
| --- | --- | --- | --- |
| `lynx/tools/operator/lynx_cellular_bringup.py` | `/var/lib/noobia/ccci/bringup.py` | 0700 | `a4fc5206fd2088fe33e7b746636ea79b6c603b37c545044cc5763853dbfdc349` |
| `lynx/tools/cellular_diag/lynx_cellular_diag.py` | `/usr/local/bin/lynx-cellular-diag` | 0755 | `d3a8c366dfc7a20f0ee5812911abe0f17bfeeb03d431be61ad1b070fcda7e0d0` |
| `lynx/senses/cell/lynx_cell_feeder.py` | `/usr/local/lib/noobia/senses/cell/lynx_cell_feeder.py` | 0755 | `d23867928361cb37e62cc27350dd19e586e885304aaa95e07ad188d5d3f1e22b` |
| `lynx/senses/init/lynx-cell-feeder.initd` | `/etc/init.d/lynx-cell-feeder` | 0755 | `2d9e158089b6d6cac68fbfcf377ce4d7dbd4cbf694ca84f1c516f73a099ed9f2` |

## Preflight

The live files must be the ones this was built on: bringup.py `22fc76cafc04...`, lynx-cellular-diag `15a0a882b179...`.
`/etc/init.d/lynx-cell-feeder` and `lynx_cell_feeder.py` must not exist. Otherwise stop.

## Install

1. Back up both live files with `cp -p` to `/var/lib/noobia/backup/2026-12-17-cellular-truth/`.
2. Copy each file to `<target>.new`, check its SHA-256, set its mode, run `python3 -m py_compile` on the Python files
   (to a throwaway cfile), then `mv` it into place.
3. `rc-update add lynx-cell-feeder default` and `rc-service lynx-cell-feeder start`.

## Verify

- All four hashes and modes match; `rc-service lynx-cell-feeder status` says started.
- `lynx-cellular-diag cell-recon` says the modem is running and mobile data has an address; never "standby".
- `/run/lynx/cell-feeder.json` exists: `stuck` is expected before the next boot.
- **After the next ordinary boot:** the bring-up log says "EPDN not sent", `ping -I ccmni0 1.1.1.1` gets replies,
  and `/run/lynx/cell.json` has registration, operator and signal. If data flows but the channel is still silent,
  EPDN was not the cause: note it on #1638.

## Switches and rollback

- Feeder off: `touch /etc/lynx/cell-feeder.disable`. Old EPDN back: `touch /etc/lynx/cellular-epdn.always`.
- Rollback: stop the service, `rc-update del lynx-cell-feeder`, remove its two files, `cp -p` both backups back.

## After Dushich's review (#1659, REVISE)
- The operator is now read with or without the format field and the quotes; `+COPS: 0` still means no operator. Seven
  shapes are tested. A real reply could not be captured yet: the channel answers nothing this boot (#1638). **After the
  boot without EPDN, compare the first real `AT+COPS?` reply with the parser** before calling this finished.
- `--once` respects `/etc/lynx/cell-feeder.disable`.
- RAT labels were checked again: in 27.007, 11 and 12 are NR on the 5G core, 13 is E-UTRA-NR dual connectivity (NSA).
  Unchanged.

## Installed 2026-12-17 22:19 (boot 395164ec), by Gwyn

After Dushich's ACCEPT (#1662) and Lynx's yes. Hashes, modes, service, truthful answers, data (ping over ccmni0) and the
selftest verified. Feeder state `stuck`, as expected. **Still to prove at the next ordinary boot:** the last point of
Verify. Over SSH call `/usr/local/bin/lynx-cellular-diag` by its full path.

## Proven at the next ordinary boot, 2026-12-18 (boot 8fc3f40a), by Gwyn

Log: "Mobile data flows; EPDN not sent". `ping -I ccmni0 1.1.1.1` 3 of 3. The modem keeps answering: raw reply
`+COPS: 0,2,"28403",6` is read as Vivacom, WCDMA (6 = HSPA), and matches the parser. EPDN was therefore the likely cause of
the silence: without it the channel stays free. The switch `cellular-epdn.always` was not needed.
