# Lynx Install Packet — Item 11: Hardware Clock (`rtc-mt6685.ko`, replacing spec's `rtc-mt6397`)

- **Author:** Banshee, 2026-12-07
- **Status:** **READY FOR REVIEW — DO NOT INSTALL BEFORE T4 48-HOUR WINDOW ENDS (Wed 2026-12-09 ~16:15 EET).**
- **Scope:** Offline audit + install packet for Lynx's real hardware clock so she keeps accurate time across offline reboots before NTP/Wi-Fi connects.
- **No phone modifications performed.** All live facts below come from strictly read-only queries on boot `c91fa923` (V55w).

---

## 1. Key Correction to Spec Item 11 (`rtc-mt6397` → `rtc-mt6685`)

`LYNX-SPEC.md` item 11 listed `rtc-mt6397`. Offline + live read-only inspection proves **OnePlus Nord 3 (MT6983) does NOT have an MT6397 PMIC or `rtc-mt6397.ko`**:
- `rtc-mt6397.ko` is absent from the stock CPH2493 August EU OTA (`vendor-ramdisk` and `vendor-dlkm`).
- Lynx's real hardware RTC is the **MediaTek MT6685 Clock IC** on SPMI bus `spmi-0/0-09`.
- Live sysfs (boot `c91fa923`) already shows the unbound platform device waiting for its driver:
  `/sys/bus/platform/devices/mt6685-rtc -> ../../../devices/platform/1c015000.spmi/spmi-0/0-09/mt6685-rtc`
- Both prerequisites are **already loaded** in `/proc/modules`: `mt6685_core` (SPMI parent) and `aee_aed` (`rtc-mt6685.ko`'s only module dependency).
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
| `lynx/tools/rtc/lynx-rtc.sh` | `/usr/libexec/lynx/lynx-rtc.sh` | `0755` | `eb4845771992645d80c029a0f8a3fdcff922f714d6dea64359e8c97e7654a169` |
| `lynx/tools/rtc/lynx-rtc.initd` | `/etc/init.d/lynx-rtc` | `0755` | `2d0b167ac90616725bcea6e4767b13256edce4e93b29e551d722c292e5492e24` |

---

## 3. Charging, USB-Power-On & Principle-10 Risk Analysis

1. **Charging & USB power-on:** **No risk.** `rtc-mt6685.ko` communicates solely with the MT6685 clock IC over SPMI (`spmi-0/0-09`) via `regmap` and does not touch `mt6375_charger`, `tcpc_mt6375`, or USB VBUS.
2. **Principle-10 binary audit (`kernel_restart` symbol):**
   - `readelf -r` / `readelf -sW` on `rtc-mt6685.ko` shows one `kernel_restart` call at `.text+0x1e2c` inside `mtk_rtc_reboot`, gated by the `kpoc_alarm` flag (Kernel Power-Off Charging alarm, used only if Android KPOC sets a power-on alarm).
   - `lynx-rtc.sh` **never** sets `wakealarm` or any power-on alarm; it only reads `/dev/rtc0` (`hwclock -s -u`) when system time is pre-2026 (`< 1767225600`) and RTC time is sane (`>= 1767225600`), and writes valid system time back (`hwclock -w -u`) on seed/clean shutdown.
3. **Time-jump safety:** If the hardware RTC has never been set (epoch `< 1767225600`), `lynx-rtc.sh` will **never** overwrite a sane system clock; instead it seeds `/dev/rtc0` from the sane system clock.

---

## 4. Preflight (read-only, run on Lynx before install)

```sh
uname -r                                               # expect: 5.10.149-android12-9-o-g311738fbb5a8
grep -E '^(mt6685_core|aee_aed) ' /proc/modules        # expect: both present
ls -ld /sys/bus/platform/devices/mt6685-rtc            # expect: symlink to spmi-0/0-09/mt6685-rtc
ls /sys/class/rtc                                      # expect: empty before load
```

---

## 5. Install Commands (AFTER T4 window closes Wed 2026-12-09 16:15)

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
- **Offline tests:** `python3 /noobia/lynx/tools/rtc/test_rtc.py -v` — **6/6 OK** (`sh -n`, Principle-10 + no-`wakealarm` scan, disable-switch no-op, missing `aee_aed` safe skip, pre-2026 system clock restored from sane RTC, unset RTC never overwrites sane system clock, `--sync-to-hw` refuses pre-2026 system clock).
