# Lynx fastboot / bootloader capability record

Verified from observed trials and written receipts. Each claim is marked
**verified (observed)** or **assumed**. This reconciles existing notes about
"RAM boots" with today's `fastboot boot` rejection. **No device command was
run to produce this record** — it is a read-only synthesis of prior receipts.

## 1. Device identity (verified)

| Field            | Value                                              | Source                         |
|------------------|----------------------------------------------------|--------------------------------|
| Model            | OnePlus Nord 3, `CPH2493`                          | build report, receipts         |
| fastboot product | `k6983v1_64`                                       | preflight receipts             |
| **SoC**          | **MediaTek MT6983 (Dimensity 8100)**               | product id `k6983`; kernel tree `oneplus_mt6983` |
| USB serial       | `89BYAY5L4T9HFUOV`                                 | receipts                       |
| Unlock           | unlocked                                           | preflight receipts             |
| Active slot      | `a` (boot_a)                                       | preflight receipts             |
| boot_a / boot_b  | `c0474552` (V53, live) / `a57ae8c9`                | Gate-1 backups (#928/#932)     |

> **Correction:** some working notes wrote "MT6761". **Lynx is MT6983.**
> MT6761 belongs to the *bf7* reference phone under `lynx/sources/bf7-linux-reference/`,
> a different device. Do not reuse MT6761 for Lynx.

## 2. Bootloader fastboot command support (verified by observed trials)

| Command | Purpose | Result on Lynx | Evidence |
|---|---|---|---|
| `getvar product/current-slot/unlocked/partition-size:boot_a` | read-only preflight | **SUPPORTED** | every preflight |
| `boot <image>` | **RAM-only trial, no write** | **NOT SUPPORTED** — `FAILED (remote: 'unknown command')` | 2026-10-10 first trial; V50; V55 `daa00772` (64 MiB OKAY 1.501 s then unknown command) |
| `fetch <partition>` | readback backup | **NOT SUPPORTED** — no `max-fetch-size` | 2026-10-10 |
| `flash boot_a <image>` | **real boot_a write** | **SUPPORTED** — 64 MiB transfer + write OKAY | 2026-10-10 supplier & lz4 trials; V50 trial |
| `reboot` | attended reboot | **SUPPORTED** | 2026-10-10; V50 |

Key facts (verified):
- The **download is always accepted** (`OKAY`); it is the **`boot` command
  itself** that is rejected. "Image transferred" is *not* evidence the
  bootloader can boot it, and it **writes nothing**.
- The **only proven way to change the boot image** is `fastboot flash boot_a
  <image>` (a real partition write), and **no successful RAM boot** appears
  in any record.
- **No kexec (verified 2026-12-05, read-only on boot 1018507a):** the live
  kernel has `# CONFIG_KEXEC is not set` and `# CONFIG_KEXEC_FILE is not set`,
  and no `kexec` tool is installed. Loading a new kernel from the running
  system is therefore impossible without a different kernel, which itself
  needs a boot-image write. This is a kernel fact, not only a boot-source one.
- **A/B:** only slot `a` has ever been booted/written; slot `b` (`a57ae8c9`)
  was never switched or written. **No slot switch has been performed.**

## 3. Reconciliation: "RAM boot" on Lynx (Tom's question)

Prior notes describing "RAM boot" all refer to the **`fastboot boot`** command
(the RAM-only, no-write trial). That command has **always** been rejected as
`unknown command` on this device, from the very first trial:

- **First trial, 2026-10-10:** "the phone accepted the complete 21,590,016-byte
  download into RAM, then rejected `fastboot boot` with `FAILED (remote:
  'unknown command')`. The native kernel was not started. No partition was
  flashed or erased." (`RECOVERY-AND-FIRST-BOOT.md`). `fastboot fetch` (readback)
  was also unsupported, so no partition backup was produced by fetch.
- **V50:** "the bootloader rejected `fastboot boot` as `unknown command`… so a
  RAM-only V50 boot is unavailable." (`V50-STATIC-NOOBIA-IP.md`)
- **Offline build report** lists as a limitation: **"Bootloader RAM boot and
  fetch commands are unsupported in observed trials."** (`build_busybox_image.py`)
- **V55, 2026-12-05 (today):** `daa00772` 64 MiB download `OKAY 1.501 s`, then
  `booting FAILED (remote unknown command)`. Same limitation, re-observed (#934).

**Conclusion (verified):** Lynx has **never successfully RAM-booted**. The
successful boot-image installs (V50, and the current V53 `c0474552`) were
**real `fastboot flash boot_a` writes — not RAM boots and not kexec.**
Precision: the 2026-10-10 supplier/lz4 *writes* succeeded (`OKAY`) but those
candidate images' Linux boot was unproven and they were **undone to stock**;
the **V50** trial is the one with a proven successful native Linux boot after
the flash.

## 4. Live state of V53 (verified; what is and is NOT live)

- **V53 is the current live `boot_a` = `c0474552` (64 MiB); `boot_b` =
  `a57ae8c9`, unchanged.** Today's failed `fastboot boot` wrote nothing, so
  both are intact.
- **60 °C battery-cell guard: LIVE** — the Alpine supervisor reads it from
  `guards.conf` (G5b, forge #826). This is a running-system change, active now.
- **V53 boot handoff: still uses 3 SHA-256 pins** —
  `persistent-openrc-handoff.sh` checks `openrc-init`, `ld-musl-aarch64.so.1`,
  and `lynx-health` by hash (`lynx-selftest boot_pins` = pass).
- **The V55 "functional boot gate" is NOT live.** It is a V55 boot-image change
  (`persistent-openrc-handoff-v55.sh`: file-present + executable + `sh -n`,
  no hash) that was **never flashed**. Do **not** claim the functional gate is
  on Lynx.
- **The V55 no-shutdown-timer removal is NOT live.** V53's boot image still
  carries its boot-path shutdown behaviour; only the 60 °C guard is active on
  the running system.

## 5. Recovery-safe guidance (no flash, no unsupported command)

- A **normal physical power-cycle** returns the untouched, verified V53. A
  `fastboot flash boot_a <V53>` restore is **not required** unless after-boot
  verification shows `boot_a` corrupted.
- **Minimize fastboot re-entries** — every entry is the real bricking lever
  (Principle 10). Prior sessions saw the device drop into fastboot /
  Orange-State recovery loops (2026-10-10; master-list item 31).
- After recovery, verify read-only: `boot_a` = `c0474552`, boot identity, LAN
  up, battery/thermal normal, and `lynx-selftest` with no **fail**. Its known
  WARN items are expected on V53 today: the thermal guard-disable flag (G7),
  quarantined replies (G11), and earlier reflex failures; early-boot sense
  failures in the first 25 min are also WARN by design (d653dd4).

## 6. Consequence for V55

Because `fastboot boot` (the V55 packet's Gate-2 RAM trial) is **not supported
on this device**, the only path to install a new boot image is a **real
`fastboot flash` of a slot** — riskier (A/B companion partitions, rescue
counters) than the status quo, and it cannot be pre-tested by RAM boot. Record
this as a **hard device constraint** so it is never re-attempted blindly. See
the V55 packet and the master open list.

## Sources (all under /noobia)

- `lynx/linux-port/docs/RECOVERY-AND-FIRST-BOOT.md` — first 2026-10-10 RAM-boot + fetch trials
- `lynx/linux-port/docs/BOOT-A-SUPPLIER-TRIAL-RESULT-20261010.md`
- `lynx/linux-port/docs/BOOT-A-LZ4-TRIAL-RESULT-20261010.md` — successful `flash boot_a` + stock undo
- `lynx/linux-port/docs/V50-STATIC-NOOBIA-IP.md` — RAM boot unavailable; successful boot_a flash + reboot
- `lynx/linux-port/docs/README-BEFORE-CONFIRMED-BOOT.md`
- `lynx/linux-port/build_busybox_image.py` — offline build report + limitations
- `lynx/linux-port/persistent-openrc-handoff.sh` vs `persistent-openrc-handoff-v55.sh` — 3 hash pins vs functional gate
- forge notes: #826 (60 °C live), #928/#932 (boot_a/b hashes), #934 (today's failed RAM trial), #935 (Dushich recovery route)
