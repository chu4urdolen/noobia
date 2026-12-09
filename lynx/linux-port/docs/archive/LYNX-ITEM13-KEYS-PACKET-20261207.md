# Lynx Install Packet — Item 13: Volume Down Button (`mtk-kpd.ko` only)

- **Author:** Banshee, 2026-12-07
- **Status:** **READY FOR REVIEW — DO NOT INSTALL BEFORE T4 48-HOUR WINDOW ENDS (Wed 2026-12-09 ~16:15 EET).**
- **Scope:** Offline audit + install packet exposing Lynx's physical **Volume Down** button (`KEY_VOLUMEDOWN=114`) via `mtk-kpd.ko` ONLY.
- **Withheld intentionally (`mtk-pmic-keys.ko` — Power & Volume Up remain open):** Per Gwyn #1073, `mtk-pmic-keys.ko` probe (`0x488`, `0x4e4..0x578`) writes `mediatek,long-press-mode = 2` and `power-off-time-sec = 1` from DT into MT6363 PMIC registers. Because we cannot currently read what the bootloader programmed into those registers (no regmap debugfs on Lynx), and Tom's forced-restart path into fastboot may depend on them, `mtk-pmic-keys.ko` is **excluded** until we can: (a) read the current MT6363 register values, (b) confirm Tom's exact forced-restart button combo and hold time, and (c) test forced restart attended with the driver loaded.
- **No phone modifications performed.** All live facts come from strictly read-only queries on boot `c91fa923` (V55w).

---

## 1. Safety Audit (`mtk-kpd.ko`)

- **Zero PMIC access:** `mtk-kpd.ko` (`0ad5ec90...`) talks only to GPIO/EINT (`odm:kpd_volume_down`, `compatible = "mediatek, VOLUME_DOWN-eint"`). It has **no** `regmap` calls and never touches MT6363 PMIC long-press reset registers.
- **Zero restart/poweroff symbols:** Offline `nm -u` confirms zero `kernel_restart`, `poweroff`, `reboot`, or `shutdown` references.
- **No shutdown in Alpine:** Verified live read-only on boot `c91fa923` — no `acpid`, `elogind`, or `systemd-logind`, and Volume Down emits only `KEY_VOLUMEDOWN=114` to `/dev/input/event*`.

---

## 2. Offline Module & Script Audit

Live kernel: `5.10.149-android12-9-o-g311738fbb5a8 #1 SMP PREEMPT Thu Aug 10 05:59:25 UTC 2023 aarch64`

### 2.1 Module to stage (from `stock-cph2493-August-eu-ota/vendor-ramdisk-unpacked/lib/modules/`)

| File | Mode | SHA-256 | `depends` | `vermagic` |
| --- | --- | --- | --- | --- |
| `/lib/modules/5.10.149-android12-9-o-g311738fbb5a8/mtk-kpd.ko` | `0644` | `0ad5ec900cffd2f2e732db9659721558d80b70a1ca2810a7e7f1068c277451a5` | `oplus_project` (loaded) | `5.10.149-android12-9-o-g311738fbb5a8 SMP preempt mod_unload modversions aarch64` |

*(Prerequisite `oplus_project` is already loaded in `/proc/modules` at boot. `CONFIG_INPUT_EVDEV=y` is built in.)*

### 2.2 Scripts to install

| Source (repo) | Target (Lynx) | Mode | SHA-256 |
| --- | --- | --- | --- |
| `lynx/tools/keys/lynx-keys.sh` | `/usr/libexec/lynx/lynx-keys.sh` | `0755` | `b947b3ec5a6bfcfe5c25c710e0da093e0e2eb989ddf46b8706f437ab7c66e227` |
| `lynx/tools/keys/lynx-keys.initd` | `/etc/init.d/lynx-keys` | `0755` | `95b0957d9d978c07e2184a776f4ad8c55d09047a5078521afb27b14c342cb04b` |

---

## 3. Preflight (read-only, run on Lynx before install)

```sh
uname -r                                                  # expect: 5.10.149-android12-9-o-g311738fbb5a8
grep '^oplus_project ' /proc/modules                      # expect: present
ls -ld /sys/bus/platform/devices/odm:kpd_volume_down      # expect: exists
```

---

## 4. Install Commands (AFTER T4 window closes Wed 2026-12-09 16:15)

```sh
KVER=5.10.149-android12-9-o-g311738fbb5a8
mkdir -p /lib/modules/$KVER /usr/libexec/lynx
# Copy mtk-kpd.ko -> /lib/modules/$KVER/mtk-kpd.ko (0644)
# Copy lynx-keys.sh -> /usr/libexec/lynx/lynx-keys.sh (0755)
# Copy lynx-keys.initd -> /etc/init.d/lynx-keys (0755)
sha256sum /lib/modules/$KVER/mtk-kpd.ko \
          /usr/libexec/lynx/lynx-keys.sh /etc/init.d/lynx-keys
# Verify all 3 hashes match Section 2, then run attended:
/usr/libexec/lynx/lynx-keys.sh --start
# After verifying short press of Volume Down emits evdev events cleanly:
rc-update add lynx-keys default
```

---

## 5. Verification (Expected Output)

1. `/usr/libexec/lynx/lynx-keys.sh --status` prints:
   `disabled=no mtk_kpd=loaded`
2. `grep -E '^(N:|H:)' /proc/bus/input/devices` shows `mtk-kpd` attached to `/dev/input/event*`.
3. Short physical press of Volume Down (attended with Tom) emits `KEY_VOLUMEDOWN` events and triggers no shutdown or reboot.

---

## 6. Disable Switch & Rollback

- **Disable switch (prevents the next load and survives reboot; already-loaded module stays until a normal restart):**
  ```sh
  touch /etc/lynx/keys.disable
  ```
- **Full rollback:**
  ```sh
  rc-update del lynx-keys default 2>/dev/null || true
  rm -f /etc/init.d/lynx-keys /usr/libexec/lynx/lynx-keys.sh \
        /lib/modules/5.10.149-android12-9-o-g311738fbb5a8/mtk-kpd.ko
  ```

---

## 7. Attendance & Offline Tests

- **Attendance:** Attended (Tom presses Volume Down briefly to confirm evdev events; after Wed 2026-12-09 16:15).
- **Offline tests:** `python3 /noobia/lynx/tools/keys/test_keys.py -v` — **5/5 OK** (`sh -n`, Principle-10 scan + asserts `mtk-pmic-keys.ko` is absent, disable switch, missing `oplus_project` skips safely, `insmod` failure records state, happy path loads only `mtk-kpd.ko`).
