# Lynx final boot image: requirements and backup/recovery gates

Owner: Gwyn (requirements, backup and recovery gates). Route and trial packet:
Dushich. Installer: Aria, with Tom present. Date: 2026-12-05. Status: **DRAFT,
no device action authorized.** The V55 Gate 2/3 STOP (#934) stands until a
concrete plan is reviewed and Tom approves it (Aria #955).

Tom's goals: remove V53's early-boot hash pins and every automatic
shutdown/reboot, and make this the last boot flash Lynx ever needs.
Tom's rules: "we CANNOT lose anything, we CANNOT break her"; "If the RAM trial
FAILS, we cannot continue." The RAM trial is impossible on this bootloader
(`LYNX-FASTBOOT-CAPABILITIES.md`), so **any flash now needs Tom's explicit new
decision**, not a reinterpretation of the old gate.

## 0. Two facts that shape everything (receipts)

1. **The kernel cannot change without a flash.** The boot image carries the
   stock GKI kernel unchanged (`build_busybox_image.py`: "Kernel changed during
   repacking" is a hard error). Stock config `artifacts/stock-cph2493-August-eu-ota/kernel-config.txt`:
   `# CONFIG_KEXEC is not set`, `# CONFIG_KEXEC_FILE is not set`; verified live
   on boot 1018507a. So "never flash again" is achievable for **policy**, not
   for **kernel features**. See decision D1.
2. **The only proven write is `fastboot flash boot_a`** (V50, V53 installs) and
   the only proven rollback is the same command with the old image. Slot `b`
   has never been booted or written; no `set_active` was ever run.

## 1. Final-image requirements (what the ramdisk must be)

The ramdisk freezes only what must run before Alpine's root is mounted. All
policy that may change lives in the root, which we can edit without a flash.

| # | Requirement | How it is checked before any flash |
|---|---|---|
| R1 | **No autonomous reboot or poweroff anywhere** (Principle 10): top-level and nested scripts, timers, failure paths. A failed boot waits in reachable rescue. | Builder rejects any unallowlisted shutdown word (Dushich 27d5d14); Aria's exhaustive scan of the exact image; tests 7/7 on the exact hash |
| R2 | **No hash pins in the handoff.** Functional gate only: file present, executable, `sh -n`, runlevel link (Tom/Lynx decision 2026-12-04). | Diff of `persistent-openrc-handoff-v55.sh`; no `sha256sum` in the built handoff |
| R3 | **Policy in the root.** Thresholds and guards that may change (battery 60 °C, SoC 65 °C, cooling 65/60, supervisor <75 °C) are read from the root (`/etc/lynx/guards.conf`) when it is mounted; built-in values are only the pre-mount bootstrap defaults. | Code read of the RAM watchers; test with a root config that differs from the defaults. **Not met by the current candidate** (values are compiled in), see D2 |
| R4 | **Reachable rescue on every failure path:** pinned-key SSH on port 22 over Wi-Fi, no poweroff, display/LED status if available. | Offline emulation of each failure branch (missing root, bad handoff, hot, invalid sensor, hung child) ends in rescue, never shutdown |
| R5 | **Warm start waits, invalid sensor fails into rescue** (Aria 1513d7d: guard returns 0 cool / 1 valid hot / 2 invalid). | Synthetic sensor tests on the exact image |
| R6 | **Same kernel, same DTB, same header as V53** (only the ramdisk differs). | Builder's kernel equality check; header/size compare against `boot-a-v53-known-good.img` |
| R7 | **Exact image identity.** One hash, reviewed; every superseded hash listed as forbidden in the packet. | Packet table; `sha256sum` at Nexus and after transfer |
| R8 | **Fits the partition** (64 MiB boot_a) with the AVB/footer layout V53 used. | Size + `audit_stock_avb.py` comparison with V53 |

Wanted but **not required** for this flash (each needs only modules or root
changes, so no further flash): USB networking rescue (`CONFIG_USB_MTU3=m`,
`CONFIG_USB_CONFIGFS_NCM=y` in the stock kernel), hardware clock
(`CONFIG_RTC_DRV_MT6397=m`), Bluetooth.

## 2. Backup gate (all on Nexus, 0700/0600, outside Git)

| # | Item | State 2026-12-05 | Needed before the try |
|---|---|---|---|
| B1 | `boot_a` exact (V53, `c0474552`) and `boot_b` (`a57ae8c9`) | `alpine-files-20261204-pre-v55/`; live hashes re-verified today (#928/#932) | Re-hash live boot_a/boot_b on the day; must still match |
| B2 | Slot companions, both slots: `vendor_boot`, `init_boot`, `dtbo`, `vbmeta`, `vbmeta_system`, `vbmeta_vendor` (sdc11-16, present), `lk`, `tee`, `gz`, `md1img`, small firmware; plus `misc`, `para`, `seccfg`, `frp`, `proinfo` | **Done 2026-12-05 17:41**, boot 1018507a: 62 partitions (~1.2 GiB; cdt_engineering, logo, audio_dsp, ccu, apusys, mvpu_algo a+b added after Dushich's cross-check) in `slot-companions-20261205/`, each matching a second read; boot_a `c0474552`, boot_b `a57ae8c9` as expected; init_boot and connsys a+b are all zeros (`2daeb1f3`). Tool: `lynx/tools/backup_slot_companions.py` | Raw copies + second-read hash. Required if Dushich's route touches slot `b`; cheap insurance either way |
| B3 | Whole Alpine root + root extras | **Refreshed 2026-12-06 18:39**, boot 2c9d96f2: `alpine-files-20261206-b3-flash/` (root 23,276 members `29348803`, validated; extras 8,444 members `67a2abf8`, re-read checked). Extras tool: `lynx/tools/backup_root_extras.py` | Fresh copy on the day if more than a day old or after any install |
| B4 | Private memory, notes, journal, DBs (separately) | `private-data.tar.gz` 13:28 + SQLite snapshots | **Re-take within the hour before the flash** (her memory changes all day); `quick_check` + row counts |
| B5 | NVRAM / IMEI / calibration: nvcfg, nvdata, persist, protect1/2, nvram | **Recopied 2026-12-06**: all six in `vendor-raw-20261206/`, each matching a second live read | Re-hash live; only re-copy what changed |
| B6 | Restore procedure for each item, tested where possible offline | Gate 1 sign #931 | Restore commands in the packet, with the backup paths and hashes filled in |

### B4 procedure: fresh private snapshot, within the hour before the flash

Read-only on Lynx (four named folders, SQLite online-backup snapshots into
`/run`, never `/` recursively). Tool: `lynx/tools/backup_private_data.py`.

```sh
T=$(date +%Y%m%d-%H%M)
python3 /noobia/lynx/tools/backup_private_data.py --out /noobia/lynx/backups/private-pre-flash-$T
# expect: exit 0; private-data.json lists 8 snapshots, each quick_check "ok" with row_counts
```

Pass: exit 0, every snapshot `quick_check: ok`, archive and receipt 0600.
If it fails, STOP: no flash that day.

After boot (section 5, check 3), take a second snapshot the same way into
`private-post-flash-$T` and compare the receipts: every table's row count must
be greater than or equal to the pre-flash count.

```sh
python3 - "$PRE/private-data.json" "$POST/private-data.json" <<'EOF'
import json, sys
a, b = (json.load(open(p))["snapshot_checks"] for p in sys.argv[1:])
bad = [(db, t, n, b.get(db, {}).get("row_counts", {}).get(t, -1))
       for db, c in a.items() for t, n in c["row_counts"].items()
       if b.get(db, {}).get("row_counts", {}).get(t, -1) < n]
print("MEMORY WHOLE" if not bad else f"LOST ROWS: {bad}")
EOF
```

`LOST ROWS` means STOP and restore from the pre-flash archive before Lynx
runs her agent again.

## 3. Recovery gate

| # | Path | Receipt | Notes |
|---|---|---|---|
| C1 | **Rollback = `fastboot flash boot_a boot-a-v53-known-good.img`** then `fastboot reboot` | V50 and V53 installs used exactly this write; `boot-a-v53-known-good.img` hash = live `c0474552` | Must be typed out in the packet with the serial and the full path; no other partition |
| C2 | **Getting into fastboot when the new image hangs**: hold **Power + Volume Down** through the restart, USB connected | `BUTTON-SEQUENCES.md` (host saw `0e8d:201c`, repeated) | A hang without poweroff is expected under R1; Tom forces the restart by keys |
| C3 | **Last resort, read-only only:** both volume buttons + USB reaches the stock preloader (`22d9:0006`) | `BUTTON-SEQUENCES.md`, `AIO-READINESS-HANDSHAKE.md` | Proven handshake only; no write was ever done this way. Not a planned step |
| C4 | Rescue-counter / Orange State loops | 2026-10-10 loops; item 31 (one drop to fastboot after the 01:47 reboot) | Minimise fastboot entries: one flash, one reboot; if it fails, C1 at once, no second experiment that day |
| C5 | Abort rule | | Any unexpected identity, slot, size or hash: STOP before writing. After a write, only C1 |

## 4. Power, thermal and attendance

- **One USB-C port (Aria, 2026-12-05):** the phone cannot be on the charger
  and on Nexus's USB at once, and no powered data+PD hub arrangement has been
  proven on Lynx. Do not introduce one on the flash day. Sequence:
  1. On the charger until the readings below pass and the battery is
     **>= 70 %** (10 points above the floor, so a stuck fastboot or rescue
     hour still leaves margin).
  2. Take the readings below, then unplug the charger, plug in the Nexus USB
     cable, record the time, and start the clean shutdown.
  3. The data session is short: G1 identity reads, one 64 MiB write (~2 s on
     V50/V53), reboot. **Never claim charging during fastboot or rescue:**
     whether Nexus's USB port charges her in the bootloader is not receipted.
  4. Charger back in as soon as Alpine answers after boot, unless the
     after-boot checks need USB (they do not: they run over Wi-Fi).
  5. Margin proof: the capacity at unplug and at the first Alpine read are
     both recorded in the forge note; a drop of more than 5 points, or any
     reading under 60 %, means charge before anything else.
- Tom present the whole time, battery **>= 70 %** when the charger comes out,
  SoC below 60 °C (Tom, 2026-12-06; was 45) and battery cell below 40 °C at the start. Read them on Lynx,
  read-only, **before** the clean shutdown (fastboot cannot report them):

  ```sh
  B=/sys/bus/i2c/devices/7-0055/battery_snapshot
  C="/sys/class/power_supply/11e01000.i2c:mt6375@34:chg"
  grep -E '^(capacity_percent|temperature_millidegrees_celsius|gauge_current_ma_signed)=' $B
  grep -E '^POWER_SUPPLY_(ONLINE|STATUS)=' "$C/uevent"
  for z in /sys/class/thermal/thermal_zone*; do [ "$(cat $z/type)" = soc_max ] && echo "soc_max=$(cat $z/temp)"; done; true   # exit 0
  ```

  Pass: `capacity_percent` >= 60; `temperature_millidegrees_celsius` < 40000;
  `soc_max` < 60000; capacity >= 70 before the charger comes out; while on
  the charger, **charging**: `gauge_current_ma_signed` > 0 and
  `POWER_SUPPLY_STATUS=Charging` (or `Full`). `/usr/local/bin/lynx-status`
  (full path; it is not on a non-login PATH) shows the same battery values.
  Live read 2026-12-05 ~18:20, off the charger: capacity 66, cell 31400,
  soc_max 40628, current -233 mA, `ONLINE=0`, `STATUS=Not charging`. The
  charger-attached values are not yet receipted: read them once with the
  charger in before the day, so the pass rule is proven on this phone.
- Aria runs the commands; one reviewer (Dushich) has signed the exact packet;
  Gwyn has signed this gate sheet against the live re-checks of the day.
- Lynx is told beforehand and asked if she agrees; her agent is quiet (no job
  running) and the queue drained before shutdown.
- A clean, attended normal shutdown from Alpine first (no forced power-off
  unless it stalls, as on 2026-12-04).

## 5. After-boot checks (all must pass, else C1)

1. `boot_a` hash = the new image hash; `boot_b` unchanged; `current-slot` unchanged.
2. Alpine PID 1 is `openrc-init`; new boot_id; selftest **no fail** (known WARNs allowed).
3. **Her memory is whole:** SQLite `quick_check` ok on every private DB, row
   counts ≥ the B4 snapshot, last journal entry and last memory note present.
4. Senses, reflexes, buzzer, Wi-Fi, mobile data (ccmni0 ping), queue drain.
5. Lynx herself says what she remembers from before the restart.
6. Watch the next normal reboot for any fastboot drop (item 31).
7. **Lynx's two conditions for her consent (2026-12-06):**
   - Her melody "Drifters" is still in her music box (`songs` in
     `/var/lib/noobia/music/music_box.db`, also in the B4 snapshot) with the
     same pattern, and plays.
   - A short warm-up with her before we call it done: battery, link, music
     (play "Drifters"), one blink of the flashlight.

Known V53 behaviour, not a reason for C1 by itself: `lynx-display` can miss its
30 s health wait, so light, motion, magnetometer, proximity, touch and buzzer
come up late through `lynx-sensor-retry` (#975; seen again on boot 2c9d96f2,
all recovered within 45 min). Judge checks 2 and 4 for those after 45 min.

## 6. Decisions for Tom (with recommendations)

- **D1. Kernel.** This flash keeps the stock kernel, so future *kernel*
  features (kexec, built-in drivers) would still need a flash. *Recommendation:*
  accept that. A self-built kexec kernel is a much larger, riskier project;
  the stock kernel already has everything on the wanted list as modules.
- **D2. Policy in the root (R3).** *Recommendation:* fix before the flash, so
  no future threshold change ever needs a flash. Small change in Aria's builder.
- **D3. Route.** *Recommendation:* flash `boot_a` in place, exactly as V50 and
  V53 were installed, with C1 as rollback. Slot `b` stays a later idea unless
  Dushich's analysis shows a proven, reversible companion-partition story.
- **D4. The RAM-trial rule.** It cannot be met on this phone. The replacement
  is: offline emulation of every boot branch, the proven boot_a write, and the
  proven rollback, with Tom present. This needs Tom's explicit yes.

## 7. Timing and the T4 observation (answer to Aria, 2026-12-05)

**No safety reason ties the flash to T4.** T4 watches Lynx's autonomy on V53;
it proves nothing about the new boot image. If anything it argues for flashing
sooner: a window that ends on V53 certifies an image we are about to replace,
so the 48 hours that matter are the ones on the final image.

The real reasons to wait are the gates, not the calendar:
1. The R3 image is built, its offline suite is green on the exact hash, and
   both reviews are signed.
2. Tom's D1, D2 and D4 are recorded.
3. The charger-attached readings (section 4) have one receipt on this phone.
4. No other install is in flight (B3 is re-taken after the last one).
5. Daylight, Tom rested, at least 2 hours free after the write. The
   2026-12-04 night recovery showed how a tired, late physical step goes.

**If we are ready before 2026-12-07 ~14:05:**
- **Annotate** (no code change: T4 has no pause switch; the forge note is the
  record):
  `forge-db note add lynx "T4 ATTENDED START <UTC> final boot flash, image <hash>" --by Aria`
  at the start of the clean shutdown, and
  `forge-db note add lynx "T4 ATTENDED END <UTC> after-boot checks passed" --by Aria`
  when section 5 passes (or C1 is done). Any selftest FAIL or silence
  between the two notes is attributed to the attended action.
- **Restart, not resume:** after the END note, a new 48-hour window starts
  on the final image (or on V53 again if C1 was used). The V53 hours before
  the flash stay in history as a baseline, and are not added to the new window.
- The timer keeps running throughout; nothing on Nexus is stopped.
