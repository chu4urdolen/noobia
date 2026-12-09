# Lynx Install Packet — Item 11: Hardware Clock (`rtc-mt6685.ko`, replacing spec's `rtc-mt6397`)

- **Author:** Banshee, 2026-12-07
- **Status:** **REVISION 2 (Gwyn, 2026-12-09): NEEDS A NEW REVIEW AND NEW YESES FROM TOM AND LYNX. DO NOT INSTALL YET.**
- **What happened with revision 1 (2026-12-09 00:14, #1152):** loading the driver made the kernel itself set the system clock from the never-set chip
  (`setting system clock to 2010-02-13`, `hctosys` = 1), before the script compared the times. Lynx was in 2010 for about 11 s. Rolled back.
  Revision 2 remembers the time before the load and puts it back right after it. A jump of a fraction of a second stays possible when the driver is
  loaded by hand; the chip has held the right time since 2026-12-09, so that jump should now be tiny.
- **Scope:** Offline audit + install packet for Lynx's real hardware clock so she keeps accurate time across offline reboots before NTP/Wi-Fi connects.
- **No phone modifications performed.** All live facts below come from strictly read-only queries on boot `c91fa923` (V55w).

---

## 1. Key Correction to Spec Item 11 (`rtc-mt6397` → `rtc-mt6685`)

`LYNX-SPEC.md` item 11 listed `rtc-mt6397`. Offline + live read-only inspection proves **OnePlus Nord 3 (MT6983) does NOT have an MT6397 PMIC or `rtc-mt6397.ko`**:
- `rtc-mt6397.ko` is absent from the stock CPH2493 August EU OTA (`vendor-ramdisk` and `vendor-dlkm`).
- Lynx's real hardware RTC is the **MediaTek MT6685 Clock IC** on SPMI bus `spmi-0/0-09`.
- Live sysfs (boot `c91fa923`) already shows the unbound platform device waiting for its driver:
  `/sys/bus/platform/devices/mt6685-rtc -> ../../../devices/platform/1c015000.spmi/spmi-0/0-09/mt6685-rtc`
- Both prerequisites are **already loaded in BusyBox `init` before OpenRC starts** (proven from V55w `26c0ccc7` image bytes):
  - `aee_aed.ko` is loaded at `primary/etc/lynx/bootstrap-base-modules.load:2`.
  - `mt6685-core.ko` is loaded at `supplement/etc/lynx/radio-clock-guard.sh:47` (during the BusyBox Wi-Fi stage).
  - Therefore `lynx-rtc.initd` safely runs `before lynx-time-sync` (without `need localmount`), restoring time from `/dev/rtc0` before `lynx-time-sync` starts on offline boots.
- `/sys/class/rtc/` is currently empty.

---

## 2. Offline Module & Script Audit

Live kernel: `5.10.149-android12-9-o-g311738fbb5a8 #1 SMP PREEMPT Thu Aug 10 05:59:25 UTC 2023 aarch64`

### 2.1 Module to stage (from `stock-cph2493-August-eu-ota/vendor-ramdisk-unpacked/lib/modules/`)

| File | Mode | SHA-256 | `depends` | `vermagic` |
| --- | --- | --- | --- | --- |
| `/lib/modules/5.10.149-android12-9-o-g311738fbb5a8/rtc-mt6685.ko` | `0644` | `5089539bcbc6f31b988eb92c55de309795f729354e25a2f690390fc20b94faf7` | `aee_aed` (already loaded) | `5.10.149-android12-9-o-g311738fbb5a8 SMP preempt mod_unload modversions aarch64` |

- OF alias: `of:N*T*Cmediatek,mt6685-rtc` (matches `mt6685-rtc`).
- Firmware files required: **none**.

### 2.2 Scripts to install

| Source (repo) | Target (Lynx) | Mode | SHA-256 |
| --- | --- | --- | --- |
| `lynx/tools/rtc/lynx-rtc.sh` | `/usr/libexec/lynx/lynx-rtc.sh` | `0755` | `258d73c8c5f2323b7d53884f2731ba3a83614a84502e4eb8adcc34f6ad551083` |
| `lynx/tools/rtc/lynx-rtc.initd` | `/etc/init.d/lynx-rtc` | `0755` | `0511e6bc21755ba2774d76af272e5aa1ac7c231ffb7b4b5b2a6fc782e724cb24` |

---

## 3. Charging, USB-Power-On & Principle-10 Risk Analysis

1. **Charging & USB power-on:** **No risk.** `rtc-mt6685.ko` communicates solely with the MT6685 clock IC over SPMI (`spmi-0/0-09`) via `regmap` and does not touch `mt6375_charger`, `tcpc_mt6375`, or USB VBUS.
2. **Principle-10 binary audit (`kernel_restart` in charger/KPOC bootmode 8 or 9 — Gwyn #1061):**
   - Disassembly of `rtc-mt6685.ko` (`5089539b`) shows the IRQ thread (`0x20c4..0x2220`) queues `mtk_rtc_work_queue` → `kernel_restart` (`0x1e2c`) whenever a power-on alarm stored in the MT6685 chip is within `-1..+4 s` of now **AND** `atag,boot` bootmode is `8` or `9` (`0x21c8: and ~1, cmp 8`). A leftover Android alarm in hardware is enough — we do not need to set one, and Lynx can self-boot on USB.
   - **Mitigation in `lynx-rtc.sh`:** Before calling `insmod`, `read_bootmode()` reads the 32-bit LE word at offset 8 of `/proc/device-tree/chosen/atag,boot` (observed `0` on normal boot `c91fa923`). If `bootmode` is `8`, `9`, missing, truncated, or unreadable, `lynx-rtc.sh` **skips `insmod`**, logs the mode, and exits 0. `lynx-rtc.sh` also never sets `wakealarm`.
3. **Time-jump safety:** a system clock that is sane (2026 or later) before the load always wins and is also written to the chip if the two differ. Only when the system has no sane time (every ordinary start, from 1970) does the chip's time count, if that is sane.

---

## 4. Preflight (read-only, run on Lynx before install)

```sh
uname -r                                               # expect: 5.10.149-android12-9-o-g311738fbb5a8
grep -E '^(mt6685_core|aee_aed) ' /proc/modules        # expect: both present
ls -ld /sys/bus/platform/devices/mt6685-rtc            # expect: symlink to spmi-0/0-09/mt6685-rtc
ls /sys/class/rtc                                      # expect: empty before load
```

---

## 5. Install Commands (after the new review and yeses; compare `date -u` with Nexus right after `--start`)

```sh
KVER=5.10.149-android12-9-o-g311738fbb5a8
mkdir -p /lib/modules/$KVER /usr/libexec/lynx
# Copy rtc-mt6685.ko -> /lib/modules/$KVER/rtc-mt6685.ko (0644)
# Copy lynx-rtc.sh -> /usr/libexec/lynx/lynx-rtc.sh (0755)
# Copy lynx-rtc.initd -> /etc/init.d/lynx-rtc (0755)
sha256sum /lib/modules/$KVER/rtc-mt6685.ko \
          /usr/libexec/lynx/lynx-rtc.sh /etc/init.d/lynx-rtc
# Verify all 3 hashes match Section 2.1 & 2.2, then test once:
/usr/libexec/lynx/lynx-rtc.sh --start
# After verify passes:
rc-update add lynx-rtc default
```

---

## 6. Verification (Expected Output)

1. `/usr/libexec/lynx/lynx-rtc.sh --status` prints:
   `disabled=no module=loaded rtc_epoch=<epoch >= 1767225600>`
2. `ls -la /dev/rtc0 /sys/class/rtc/rtc0` shows `rtc0` bound to `mt6685-rtc`.
3. `hwclock -r -u -f /dev/rtc0` prints the current UTC date/time within a few seconds of `date -u`.
4. `cat /run/lynx/rtc.state` shows `status=ready module=loaded`.

---

## 7. Disable Switch & Rollback

- **Disable switch (instant, survives reboot):**
  ```sh
  touch /etc/lynx/rtc.disable
  ```
- **Full rollback:**
  ```sh
  rc-update del lynx-rtc default 2>/dev/null || true
  rm -f /etc/init.d/lynx-rtc /usr/libexec/lynx/lynx-rtc.sh \
        /lib/modules/5.10.149-android12-9-o-g311738fbb5a8/rtc-mt6685.ko
  ```
  *(Does not force-`rmmod` on a live kernel; next normal reboot leaves `rtc-mt6685` unloaded.)*

---

## 8. Attendance & Offline Tests

- **Attendance:** Lightly attended (SSH session with Aria/Banshee after the 48-hour T4 window closes Wed 2026-12-09 ~16:15 EET; no physical cable required).
- **Offline tests:** `python3 /noobia/lynx/tools/rtc/test_rtc.py -v` — **10/10 OK; the fake driver now sets the clock like the real kernel, and revision 1 fails it** (`sh -n`, Principle-10 + no-`wakealarm` scan, disable-switch no-op, bootmode 8/9/missing/truncated all skip `insmod`, `before lynx-time-sync` without `need localmount`, missing `aee_aed` safe skip, pre-2026 system clock restored from sane RTC, unset RTC never overwrites sane system clock, `--sync-to-hw` refuses pre-2026 system clock).
