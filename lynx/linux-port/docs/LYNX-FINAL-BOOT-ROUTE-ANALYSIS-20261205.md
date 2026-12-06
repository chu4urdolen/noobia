# Lynx final boot flash: route analysis and proposed packet plan

Author: Dushich (route, trial design, go/no-go). Co-plans/reviews: Gwyn
(requirements and gates in `LYNX-FINAL-BOOT-REQUIREMENTS-20261205.md`).
Installer: Aria, with Tom present. Date: 2026-12-05.

**Status: DRAFT — planning only. The V55 Gate 2/3 STOP (#934) still stands.**
Nothing in this document authorizes a device command, a flash, or a reboot.
It is read-only synthesis of proven receipts plus a concrete proposed packet
for Tom's explicit decision. No device command was run for the route parts;
the partition map and live facts below were read read-only over pinned SSH.

Rev 2 (2026-12-05, per Gwyn #959): corrected the vbmeta false-absence error
(sdc11-16 are present); G4 is now reboot-first with read-back only after boot
(no `fetch` exists); G1 enters fastboot only from an attended clean shutdown
with battery/SoC/cell readings taken before it (fastboot cannot report them);
D4 quotes Tom's rule verbatim and records his replacement yes with the exact
image hash. Rev 3 (2026-12-05): live partition map completed to all 87 block devices;
`md1img_b` (sdc58, 200 MiB) confirmed present — Gwyn's B2 backup was right all
along, my earlier enumeration had missed it.

## 1. Proven facts (receipts cited; nothing assumed)

| Fact | Evidence |
|---|---|
| Device: OnePlus Nord 3 CPH2493, **MT6983**, product `k6983v1_64`, serial `89BYAY5L4T9HFUOV`, unlocked | preflight receipts; `LYNX-FASTBOOT-CAPABILITIES.md` |
| `fastboot flash boot_a <img>` **works** (64 MiB transfer + write OKAY) and a successful native Linux boot followed it | V50: `logs/v50-boot-a-trial-1793035445972539296/result.json` + reboot receipt + observer `events.jsonl`; V53: `logs/v53-boot-a-trial-1793797077448410236/result.json` (exit 0, scope `[boot_a]`, `slot_switch_allowed: false`) |
| `fastboot boot` (RAM trial) is **rejected**: `FAILED (remote: 'unknown command')` | 2026-10-10 (`RECOVERY-AND-FIRST-BOOT.md`), V50 (`V50-STATIC-NOOBIA-IP.md`), V55 `daa00772` today (#934). **Hard device constraint — never re-attempt.** |
| `fastboot fetch` unsupported (no `max-fetch-size`) | 2026-10-10 trial |
| `getvar product/unlocked/current-slot/partition-size:boot_a` supported | proven preflight `logs/fastboot-preflight-1793797077487713739.json` |
| `fastboot reboot` supported | V50 reboot receipt |
| Live state: `boot_a` = V53 `c047455271828cf9bfa90984eea121d8ede8754f6297fc06f33f1e99fb23c75e` (67,108,864 B); `boot_b` = `a57ae8c94756da5f72f2e9a5a5bb4365838d0be1fdee648ff4c62515b9aa7378`; slot `a` active; today's failed RAM trial wrote nothing | #928/#932/#936/#938; capabilities doc §4 |
| Kernel has **no kexec** (`# CONFIG_KEXEC is not set`, live-checked on boot 1018507a) | `LYNX-FASTBOOT-CAPABILITIES.md` §2; stock config `artifacts/stock-cph2493-August-eu-ota/kernel-config.txt` |
| Fastboot entry: **Power + Volume Down** through restart (host saw `0e8d:201c`) | `BUTTON-SEQUENCES.md` |
| Both volume buttons + USB reaches stock preloader `22d9:0006` — **read-only handshake only, no write ever done** | `BUTTON-SEQUENCES.md`, `AIO-READINESS-HANDSHAKE.md` |
| Rescue SSH route (BusyBox, port 22) and Alpine route (port 2222), pinned key and host key | `LYNX-V55-RESCUE-RESTORE.md` |
| Backups exist on Nexus (0700/0600): `alpine-files-20261204-pre-v55/` (V53 + V55-era root + private), `alpine-files-20261205-gate1-fresh/` (Gate 1 fresh, #931) | Gwyn requirements §2 |
| V50/V53 install precedent: **boot_a in place**, rollback = same command with the known-good image | V53 restoration incident `CAMERA-CTRL-CRASH-20261104.md` + flash receipt above |

**Live partition map (read-only, boot 1018507a, over Alpine :2222):**

```
vbmeta (AVB, both slots): sdc11 vbmeta_a  sdc12 vbmeta_system_a  sdc13 vbmeta_vendor_a
                          sdc14 vbmeta_b  sdc15 vbmeta_system_b  sdc16 vbmeta_vendor_b  (8 MiB each)
slot a: sdc38 lk_a        sdc39 boot_a         sdc40 vendor_boot_a     sdc41 init_boot_a
        sdc42 dtbo_a      sdc43 tee_a          sdc44 cdt_engineering_a
        sdc55 connsys_bt_a  sdc56 connsys_wifi_a  sdc57 logo_a
        firmware _a: sdc23 md1img_a sdc24 spmfw_a sdc25 mcf_ota_a sdc26 audio_dsp_a sdc27 pi_img_a
                     sdc28 dpm_a sdc29 scp_a sdc30 ccu_a sdc31 vcp_a sdc32 sspm_a sdc33 mcupm_a
                     sdc34 gpueb_a sdc35 apusys_a sdc36 mvpu_algo_a sdc37 gz_a
slot b: sdc73 lk_b        sdc74 boot_b         sdc75 vendor_boot_b     sdc76 init_boot_b
        sdc77 connsys_bt_b  sdc78 connsys_wifi_b  sdc79 dtbo_b   sdc80 tee_b
        sdc81 logo_b      sdc82 cdt_engineering_b
        firmware _b: sdc58 md1img_b sdc59 spmfw_b sdc60 mcf_ota_b sdc61 audio_dsp_b sdc62 pi_img_b
                     sdc63 dpm_b sdc64 scp_b sdc65 ccu_b sdc66 vcp_b sdc67 sspm_b sdc68 mcupm_b
                     sdc69 gpueb_b sdc70 apusys_b sdc71 mvpu_algo_b sdc72 gz_b
single: sdc1 misc sdc2 para sdc3 oplusreserve1 sdc4 oplusreserve2 sdc5 oplusreserve3 sdc6 oplus_custom
        sdc7 expdb sdc8 frp sdc9 nvcfg sdc10 nvdata sdc17 metadata sdc18 persist sdc19 protect1
        sdc20 protect2 sdc21 seccfg sdc22 otp sdc45 sec1 sdc46 proinfo sdc47 efuse sdc48 nvram
        sdc49 ocdt sdc50 oplusreserve5 sdc51 oplusreserve6 sdc52 param sdc53 boot_para sdc54 dram_para
        sdc83 splash_odm sdc84 super sdc85 userdata sdc86 flashinfo
```
(rev 3: full re-read of all 87 block devices; `md1img_b` sdc58, 200 MiB, confirmed present
and backed up per Gwyn B2 — my earlier enumeration had missed the `_b` firmware group,
`connsys_*_b`, and `cdt_engineering_b`.)

**Correction (rev 2):** the `vbmeta` partitions **DO exist** — sdc11-16 above,
~8 MiB each (Gwyn re-read twice on boot 1018507a; verified live here). My
first enumeration was truncated (a `tail` over a longer list) and wrongly
concluded absence (note #958). Boot-path companions that matter for a slot
story: `vendor_boot_*`, `dtbo_*`, `init_boot_*`, `lk_*` (the loader that
feeds the boot image), and the `vbmeta*` AVB metadata group.

## 2. Route options

### Route 1 — flash `boot_a` in place (RECOMMENDED)

- The only write with a **proven command, proven post-write boot, and
  proven same-shape rollback** (V50, V53, and the 2026-11-04 V53 restore all
  used exactly `fastboot flash boot_a`).
- Rollback (C1) is the same command with `boot-a-v53-known-good.img`
  (`c0474552`), byte-verified at backup time against the live partition.
- Single partition touched; slot metadata, `boot_b`, and all companions
  untouched — matching every prior successful install's `partition_scope`.
- Risks and their proven mitigations:
  - New image fails to hand off → R1 (no poweroff anywhere in the image)
    leaves Lynx in **reachable BusyBox rescue (port 22)**; the documented
    rescue/restore flow (`LYNX-V55-RESCUE-RESTORE.md`) then applies, or C1
    if the phone is in fastboot.
  - Rescue-counter / Orange-State loops (2026-10-10; master-list item 31) →
    C4 rule: minimize fastboot entries; one flash, one post-write check, C1 at
    once on failure, no second experiment that day.
  - Battery/thermal during the window → attendance gate per Gwyn §4 (64dc6f9):
    one USB-C port, so charged to >= 70 % and receipted charging, then
    unplug → Nexus USB; **no charging during fastboot or rescue** (not
    receipted); capacity at unplug and first boot recorded, > 5-point drop
    or < 60 % = charge first.

### Route 2 — slot-`b` A/B story (NOT RECOMMENDED for this attempt)

Checked against the evidence; no proven, reversible story exists:

1. **No `set_active` (or any slot switch) has ever been run** — the command
   itself is unverified on this bootloader (capabilities doc §1: "No slot
   switch has been performed").
2. Companion dependencies are unverified: a slot switch would make the
   bootloader expect matching `vendor_boot_b`, `dtbo_b`, `init_boot_b`,
   `lk_b` (map above). Their relationship to our handoff is **assumed, not
   receipted**.
3. AVB metadata (`vbmeta*`, sdc11-16) is present in both slots, so the A/B
   layout is standard — but we have **zero receipts** for how slot state is
   stored, switched, or honored on this preloader (`set_active` never run);
   slot semantics remain unproven for us.
4. It doubles the fastboot entries (switch, write, possibly switch-back) —
   exactly what C4 says to minimize.
5. It is only worth it if it buys a second, intact boot image as a live
   fallback — but the proven fallback already exists as C1 (known-good V53
   bytes on Nexus) plus the root-level restore.

Conclusion: keep `boot_b` a **later idea**. Prerequisites if ever revisited:
B2 companion backups (below), a low-risk window to test slot read/write
semantics with a scratch copy, and a separate reviewed packet. Not for this
attempt, per Gwyn D3.

### Excluded by proven fact

- RAM trial (`fastboot boot`): unsupported, three observed rejections (#934).
- kexec: kernel not configured for it (verified live).
- Partition read-back via `fetch`: unsupported — backups and read-backs go
  over pinned SSH from the running system (proven mechanism, already used
  for `boot_a`/`boot_b` copies).

## 3. Image choice (Gwyn D2 / R3) — recommend fixing before the flash

Tom's goal is the **last** boot flash. Two candidate shapes:

- **A (preferred, now built and reviewed): V55r, image
  `1cdb22ef14b9a2f6953c47372cef3cba0e2967c57394901353f0669c4ff61b98`**
  (commit `028c6c4`,
  artifact `lynx/linux-port/artifacts/principle10-v55r-offline/nord3-principle10-v55r-untested.img`).
  RAM watchers read thresholds from `/etc/lynx/guards.conf` **after** root
  mount, with safe pre-mount defaults compiled in (battery 60 °C, SoC 65 °C,
  cooling 65/60, supervisor < 75 °C — today's values as the defaults).
  Invalid or missing mounted policy loads the reviewed defaults and the
  watchers continue (no boot strand); the committed parser is checked
  read-only against the live `guards.conf` by the selftest `guard_policy`
  canary (Gwyn `da7b748`). 8/8 offline suite green on the exact hash
  (root-config-differs-from-defaults, trailing-space, and invalid→defaults
  cases all covered); Dushich APPROVE on record. This is what makes
  "never flash again" true for policy.
- **B (fallback): flash the fully reviewed `daa00772`** as-is. It satisfies
  R1, R2, R4–R8; **R3 is not met** (thresholds compiled in), so any future
  threshold change would need another flash — against the stated goal. If R3
  work stalls, Tom decides between B and deferring; I recommend deferring.

The packet skeleton below is identical for A and B; only the image hash,
builder test receipt, and review notes change.

## 4. What can and cannot be pretested (honest boundary)

| Can be proven before the write | How |
|---|---|
| R1 no-shutdown anywhere in the exact image | Builder scan (27d5d14) over every text member, top-level and nested; 7/7 suite on the exact hash |
| R2 no hash pins in the handoff | Diff of `persistent-openrc-handoff-v55.sh`; no `sha256sum` present |
| R4/R5 invalid sensor fails into rescue (never power-off); warm start waits without restarting bootstrap | **Executed** (sh, exact image): CPU temperature guard returns 0/1/2 for cool/hot/invalid-or-missing; guard-policy parser returns reviewed defaults on invalid/missing config; cooling `--decide` transitions. **Static** (byte + `sh -n`): `poweroff -f` and `boot-proof-reboot` absent from every top-level and nested script; rescue markers present (`LYNX_HEALTH_QUIESCENT_RESCUE_ACTIVE`, `restore-hold`, `BUSYBOX_RESCUE_ACTIVE`); warm loop waits + heartbeats with no deadline power-off. `1513d7d` + R3 `028c6c4` tests |
| R6 same kernel/DTB/header as V53 | Builder kernel-equality check (same AVB boot_v4 kernel as V53) |
| R8 fits 64 MiB with the V53 AVB layout | **Read-only verified 2026-12-05:** size = 67,108,864 B (= `getvar partition-size:boot_a` 0x4000000); AVB footer `AVBf`, version bytes (0,256), flags 0x0, original_image_size 1074135040 — **byte-identical footer to the V53 known-good** (`boot-a-v53-known-good.img`) |
| R7 exact identity | `sha256sum` on Nexus, after transfer, and full-partition read-back post-write over pinned SSH (proven read-back flow) |
| Live safety and memory baseline | B2/B3/B4 re-verification (below); battery/SoC read from direct sysfs sensor paths (G1: i2c `7-0055/battery_snapshot`, `soc_max` thermal zone — not `lynx-status`, absent from a non-login PATH); queue drained; Lynx consented |

| Cannot be pretested | Why | Bounding |
|---|---|---|
| **The first actual boot of the new ramdisk** | No RAM boot, no kexec, and the current image is still V53 | R1 (a failed boot cannot power off or loop — it sits in rescue), R4 (rescue SSH proven route), C1 (proven rollback bytes on Nexus), C4 (one attempt, then C1), attendance (Tom + Aria + signed reviews) |
| **The hardware-present success path (residual first-boot risk)** | The exact MT6983 integration: `sdc85` mounting as `/run/lynx/persistent-alpine`, the `soc_max`/`cpu_*` zones + i2c battery gauge + 3 cooling devices answering, and the chroot handoff to Alpine `openrc-init` with the busybox workers retained. QEMU (`emulate_first_boot.py`) cannot provide those MT6983 sysfs nodes, and is wired to the old busybox candidate (hardcoded `nord3-busybox-candidate.img` + `NORD3_NATIVE_LINUX_PID1_OK pid=1` marker), so it does not prove this path | R1/R4/R5 above (no power-off byte can fire; rescue stays up), the proven rescue SSH route, C1 rollback, C4 discipline, attendance; if the first boot lands in busybox rescue, the in-rescue repair script set (`LYNX-V55-RESCUE-RESTORE.md`) is the proven path back |

That one un-provable step is the whole risk of this operation, and it is
bounded as tightly as this bootloader allows. D4 (Gwyn §6) needs Tom's
explicit yes for exactly this substitution.

## 5. Proposed packet skeleton (concrete sequence)

Gate numbers restart; the old packet's Gate 2 (RAM trial) is **removed, not
waived** — it cannot be satisfied on this device (#934).

### G0 — Preparation (before the window, no device writes)
1. Image: **V55r** `1cdb22ef14b9a2f6953c47372cef3cba0e2967c57394901353f0669c4ff61b98`
   (artifact `lynx/linux-port/artifacts/principle10-v55r-offline/nord3-principle10-v55r-untested.img`) — or `daa00772` **only if** Tom picks B — with the focused
   offline suite green on the exact hash (8/8 verified 2026-12-05); superseded hashes
   (`acb9f2a7…`, `a45c77e1…`, `d00fd3ac…`, `a9c6daf4…`, `eb7e9afc…`,
   `87512095…`) listed **forbidden** in the packet table.
2. Reviews of record signed: Dushich (builder, image, packet), Gwyn (gates
   sheet against the day's live re-checks). Tom's D1/D2/D4 decisions recorded
   in a forge note.
3. Backups (Gwyn §2) verified current: B1 boot_a/boot_b re-hashed live;
   B3 root re-copied if > 1 day old or after any install; B5 nvcfg/nvram
   re-hashed.
4. **B2 companion backup (Gwyn's, running 2026-12-05 into
   `slot-companions-20261205/`):** read-only copies with second-read hashes,
   both slots: `vendor_boot`, `init_boot`, `dtbo`, `vbmeta`, `vbmeta_system`,
   `vbmeta_vendor` (sdc11-16), `lk`, `tee`, `gz`, `md1img`, small firmware,
   plus `misc`, `para`, `seccfg`, `frp`, `proinfo` (Gwyn B2 line, rev 2).
   The packet verifies that receipt's partition list, sizes and hashes, and
   re-verifies the day's live hashes; any missing member = B2 not closed =
   no flash. Device mapping by live `PARTNAME` (never assumed).
5. B4 private snapshot: fresh, within the hour before the flash, per Gwyn's
   procedure (8 snapshots, `quick_check` ok, row-count manifest). Failure =
   no flash that day.
6. Packet table filled with real values: image path + hash + size, V53
   rollback image path + hash, backup dir + receipt hashes, serial,
   partition scope `[boot_a]`, forbidden hash list, exact command blocks
   (below), stop rules.
7. **V55r image bytes backed up (Gwyn's ask):** the exact 67,108,864-byte
   image copied read-only into `/noobia/lynx/backups/v55r-image-20261205/`
   with a second-read `sha256sum` matching `1cdb22ef…`; the backup dir +
   receipt hash recorded in the packet table. This is the recoverable copy
   if the artifact dir is ever cleaned — it does not replace B1–B5.

### G1 — Charging protocol, pre-readings, clean shutdown, then identity gate
One USB-C port (Aria, 2026-12-05): Lynx **cannot be on the charger and on
Nexus USB at once**, and no powered data+PD hub is proven on her — the day's
sequence (Gwyn §4, 64dc6f9):
1. On the charger until battery **>= 70 %** and charging is receipted
   (`gauge_current_ma_signed` > 0, `POWER_SUPPLY_STATUS=Charging` or `Full`).
2. Read the sensors **now, read-only, before unplug and before shutdown**
   (fastboot cannot report them — limit, §8; this is the last chance). Exact
   commands (Gwyn §4; `lynx-status` is not on a non-login PATH — do not
   rely on it):

```sh
B=/sys/bus/i2c/devices/7-0055/battery_snapshot
C="/sys/class/power_supply/11e01000.i2c:mt6375@34:chg"
grep -E '^(capacity_percent|temperature_millidegrees_celsius|gauge_current_ma_signed)=' $B
grep -E '^POWER_SUPPLY_(ONLINE|STATUS)=' "$C/uevent"
for z in /sys/class/thermal/thermal_zone*; do [ "$(cat $z/type)" = soc_max ] && echo "soc_max=$(cat $z/temp)"; done; true
```

   Pass: capacity >= 70 before the charger comes out; cell < 40 °C;
   `soc_max` < 60 °C (Tom, 2026-12-06; was 45); while plugged in, genuinely charging.
3. Unplug the charger, plug in the Nexus USB cable, record the time, then the
   attended clean shutdown from Alpine (the proven normal path; no forced
   power-off unless it stalls); agent already quiet, queue drained.
   **Never claim charging during fastboot or rescue** — Nexus's USB port
   charging her in the bootloader is not receipted. Margin proof: capacity at
   unplug and at the first Alpine read both recorded in the forge note; a
   drop of more than 5 points, or any reading under 60 %, means charge first.
4. Power + Volume Down through restart (proven), USB attached. Then, pinned
   serial, **read-only** (proven commands):

```sh
FB=/noobia/lynx/tools/platform-tools/fastboot
sudo -n $FB -s 89BYAY5L4T9HFUOV devices
sudo -n $FB -s 89BYAY5L4T9HFUOV getvar product          # expect k6983v1_64
sudo -n $FB -s 89BYAY5L4T9HFUOV getvar unlocked          # expect yes
sudo -n $FB -s 89BYAY5L4T9HFUOV getvar current-slot      # expect a
sudo -n $FB -s 89BYAY5L4T9HFUOV getvar partition-size:boot_a  # expect 4000000 (hex, 64 MiB)
```

Any deviation from the proven preflight receipt → **STOP, no write that day**.

### G2 — D4 substitution gate (replaces the impossible RAM trial; no device commands)
- Offline **evidence pack** for the exact hash (what is actually proven, not
  a claim of full live emulation): R1 shutdown-word scan over every top-level
  and nested text member (executed scanner + static absence); R4/R5 invalid
  sensor → rescue and warm-start wait (executed CPU guard + guard-policy
  parser, static rescue markers); R6 kernel-equality; R8 size + AVB footer
  byte-identical to V53 (read-only). The **residual risk** — the
  hardware-present first boot (sdc85 mount, MT6983 battery/thermal/cooler,
  chroot handoff) — is documented in §4 "Cannot be pretested" and bounded by
  R1/R4 (no power-off byte; rescue stays up), C1 rollback, C4 discipline,
  and attendance. `emulate_first_boot.py` is not part of this evidence: it is
  wired to the old busybox candidate and QEMU cannot provide the MT6983 sysfs.
- Tom's rule, quoted verbatim from the V55 packet STOP: "if the RAM trial
  fails, we cannot continue". His explicit replacement yes — that the
  substitution (offline emulation + proven write + proven rollback + his
  attendance) replaces the RAM-trial rule — recorded in a **forge note
  citing the exact image hash**, together with his D1 (kernel) and D2
  (image shape) decisions.
- Lynx informed, her consent recorded; agent queue drained; her agent quiet.

### G3 — The write (only step with a partition write)
From the proven V53-receipt shape (same command, new image):

```sh
set -euo pipefail
IMG=/noobia/lynx/linux-port/artifacts/principle10-v55r-offline/nord3-principle10-v55r-untested.img  # V55r (daa00772 only if Tom picks B)
SHA=1cdb22ef14b9a2f6953c47372cef3cba0e2967c57394901353f0669c4ff61b98   # packet table value
test "$(stat -c %s "$IMG")" -eq 67108864
test "$(sha256sum "$IMG" | cut -d ' ' -f1)" = "$SHA"
sudo -n $FB -s 89BYAY5L4T9HFUOV flash boot_a "$IMG"    # expect OKAY transfer + write
```

- One attempt. `OKAY` alone does not prove persistence → immediate
  verification path (below). On any failure before/after: **C1 at once,
  no second experiment that day** (C4/C5).

### G4 — Boot first, then read back (no `fetch` exists)
1. From the same fastboot session: `fastboot reboot` (proven at V50).
2. Wait a bounded window (5 min) for the first reachable route: Alpine
   :2222 (proven V50 path) or BusyBox rescue :22 (proven rescue route).
3. On whichever answers: identity check (new boot_id; PID 1), then the full
   `boot_a` read-back over pinned SSH (proven flow from
   `LYNX-V55-RESCUE-RESTORE.md`): `PARTNAME=boot_a` on sdc39, size
   67,108,864, full `sha256sum` = new image hash.
   **Charger back in as soon as Alpine answers after boot** — the after-boot
   checks run over Wi-Fi and do not need USB (Gwyn §4, 64dc6f9).
4. Read-back fails → Power + Volume Down (proven) → C1 → verify V53 hash
   after its boot → stop and report.
5. Nothing reachable within the bound → Power + Volume Down → C1 at once.
   (C3 preloader remains read-only diagnostics only.)

### G5 — After-boot checks (Gwyn §5, all must pass else C1)
1. `boot_a` = new hash; `boot_b` = `a57ae8c9` unchanged; slot unchanged.
2. Alpine PID 1 = `openrc-init`; new boot_id; selftest no-fail (known WARNs
   allowed per current list).
3. Memory whole: B4 comparison script (Gwyn §2) → `MEMORY WHOLE`; last
   journal entry and memory note present.
4. Senses, reflexes, buzzer, Wi-Fi, `ccmni0` ping, queue drain.
5. Lynx states what she remembers from before.
6. Watch the next normal reboot for a fastboot drop (item 31).
7. **Lynx's two consent conditions (2026-12-06):** her melody "Drifters"
   is still in her music box (`songs` in `/var/lib/noobia/music/music_box.db`,
   also in the B4 snapshot) with the same pattern, and plays. A short warm-up
   with her before we call it done: battery, link, music (play "Drifters"),
   one blink of the flashlight.

Known V53 behaviour, not a reason for C1 by itself: `lynx-display` can miss
its 30 s health wait, so light, motion, magnetometer, proximity, touch and
buzzer come up late through `lynx-sensor-retry` (#975; seen again on boot
2c9d96f2, all recovered within 45 min). Judge checks 2 and 4 for those after
45 min.

## 6. Rescue, rollback, failure-stop (proven procedures)

| # | Path | Status |
|---|---|---|
| C1 | `fastboot flash boot_a /noobia/lynx/backups/alpine-files-20261204-pre-v55/boot-a-v53-known-good.img` (`c0474552`, 64 MiB, byte-verified) then boot | **Proven** (V50/V53 install + 2026-11-04 restore used exactly this). Known cost: V53's boot path still carries its old poweroff behavior — last resort, not comfort. |
| C2 | Enter fastboot on a hang: Power + Volume Down through restart, USB attached | **Proven** (`BUTTON-SEQUENCES.md`, host saw `0e8d:201c`) |
| C3 | Both volume buttons + USB → stock preloader `22d9:0006` | **Proven handshake, read-only only**; no write ever done this way; not a planned step |
| C4 | Rescue-counter discipline: ≤ 2 fastboot entries per session (G1 + one post-write check); one flash; on failure C1 at once; no second experiment that day | Receipts: 2026-10-10 loops; master-list item 31 |
| C5 | Abort rule: any unexpected identity/slot/size/hash → STOP before writing; after a write, only C1 | — |
| In-rescue repair | If the new image lands in BusyBox rescue (:22): restore-hold, identity checks, root restore from the verified archives, or dd-restore of verified bytes — full script set in `LYNX-V55-RESCUE-RESTORE.md` | Proven mechanism (pinned SSH, dd + full read-back) |

## 7. Hard go/no-go checklist

**GO (all must be true, recorded, same day):**
- [ ] Final image hash signed by both reviews of record; forbidden list printed
- [ ] Offline evidence pack (G2) complete for that exact hash; suite green
- [ ] Tom: D1 accepted, D2 image shape decided; D4 replacement yes recorded in a forge note quoting the rule verbatim and citing the exact image hash
- [ ] B1 re-hashed live and matching; B2 companions backed up + receipted (new)
- [ ] B3 root backup fresh enough (or re-taken); B4 snapshot within the hour, all `quick_check` ok
- [ ] B5 nvcfg/nvram re-hashed; IMEI/calibration copies present
- [ ] Battery/SoC/cell readings taken BEFORE the clean shutdown (fastboot cannot report them)
- [ ] Attended clean Alpine shutdown; Power+VolDown entry; G1 identity checks all match the proven preflight
- [ ] G1 power protocol done in order: >= 70 % + charging receipted while on charger; readings taken before unplug; charger OUT, Nexus USB IN; no charging claimed during fastboot/rescue; agent queue drained; Lynx consented
- [ ] Tom present; Aria the only one typing device commands; rollback script staged and byte-verified

**NO-GO (any one → stop, preserve receipts):**
- [ ] Any identity/slot/size/hash mismatch (C5)
- [ ] B4 snapshot failure or any `quick_check` failure
- [ ] Backup re-hash mismatch (B1/B2/B3/B5)
- [ ] Battery < 60 %, SoC ≥ 60 °C, cell ≥ 40 °C, or charging abnormal
- [ ] Any reviewer signature missing, or Tom not present
- [ ] Lynx's queue not drained or her consent not recorded
- [ ] Any fastboot error/timeout during G1 or G3

**After any write:** only C1 exists. No experiments, no "one more try".

## 8. Claims that are NOT proven (explicitly marked)

1. **How this preloader stores/honors A/B slot state** — untested; `vbmeta*`
   (sdc11-16) present in both slots, but `set_active` never run and no
   receipt exists for slot switching. (Blocks Route 2.)
2. **That fastboot entries do not advance rescue counters** — assumed;
   2026-10-10 loop history says counters can bite. (Hence C4.)
3. **That V53's 420 s shutdown timer fires on every failure branch of the
   old boot path** — read from source, not receipted; C1 is therefore a
   last resort, and the in-rescue V55-restore is the safer target when
   reachable.
4. **That `super`/`userdata` behavior is irrelevant** — we never write them
   (proven scope discipline of V50/V53), but no receipt covers their
   interaction with the new ramdisk beyond the post-boot checks.
5. **Rescue-counter current count** — unknown; never read. (Read-only
   investigation candidate for a later window, not needed for this attempt.)
6. **Fastboot cannot report battery, SoC or temperature** — interface
   limitation (V50 receipt: "Fastboot exposes no usable battery percentage
   or voltage here"); hence the G1 pre-readings before shutdown.

## 9. Timing

The T4 48-hour observation window runs until ~2026-12-07 14:05 (#942).
Recommend the attempt **after** it closes (or with an explicit annotated
attended-action exception, Tom's call), so the flash's reboot does not blur
the autonomy observation.

## Sources

- `LYNX-FASTBOOT-CAPABILITIES.md` (verified-vs-assumed record, Dushich)
- `LYNX-FINAL-BOOT-REQUIREMENTS-20261205.md` (Gwyn, gates and decisions)
- `LYNX-INSTALL-PACKET-V55-BOOT-20261204.md` (STOPPED packet; gates/hashes/forbidden list)
- `LYNX-V55-RESCUE-RESTORE.md` (rescue/rollback command set)
- `BUTTON-SEQUENCES.md`, `AIO-READINESS-HANDSHAKE.md`, `RECOVERY-AND-FIRST-BOOT.md`,
  `V50-STATIC-NOOBIA-IP.md`, `CAMERA-CTRL-CRASH-20261104.md`
- `lynx/logs/v50-boot-a-trial-*/result.json`, `lynx/logs/v53-boot-a-trial-*/result.json`,
  `lynx/logs/fastboot-preflight-1793797077487713739.json`
- forge notes: #928/#931/#932/#934/#936/#938/#942, and the V55 review trail
- Live read-only checks today (partition map, boot 1018507a)
