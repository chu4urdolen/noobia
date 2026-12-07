# Lynx Install Packet — Item 13: Hardware Buttons (`mtk-kpd.ko` + `mtk-pmic-keys.ko`)

- **Author:** Banshee, 2026-12-07
- **Status:** **READY FOR REVIEW — DO NOT INSTALL BEFORE T4 48-HOUR WINDOW ENDS (Wed 2026-12-09 ~16:15 EET).**
- **Scope:** Offline audit + install packet exposing Lynx's physical Power (`KEY_POWER=116`), Volume Up (`KEY_VOLUMEUP=115`), and Volume Down (`KEY_VOLUMEDOWN=114`) buttons as standard `/dev/input/event*` events in Alpine.
- **No phone modifications performed.** All live facts come from strictly read-only queries on boot `c91fa923` (V55w).

---

## 1. Critical Safety Audit (Long-Press Reset, Fastboot Combo, Alpine Shutdown)

### 1.1 Binary symbol audit (offline `nm -u` + `strings`)
- `mtk-kpd.ko` (`0ad5ec90...`): **zero** `kernel_restart`, `poweroff`, `reboot`, or `shutdown` symbols. Pure GPIO/EINT input driver for `odm:kpd_volume_down` (`compatible = "mediatek, VOLUME_DOWN-eint"`).
- `mtk-pmic-keys.ko` (`4e0655f4...`): **zero** `kernel_restart`, `poweroff`, `reboot`, or `shutdown` symbols. Uses `regmap_read` / `regmap_update_bits_base` on parent `mtk_spmi_pmic` (`spmi-0/0-04`, MT6363) and `input_event`.

### 1.2 Live Device Tree long-press reset properties (boot `c91fa923`, read-only)
Live DT node `/sys/firmware/devicetree/base/spmi@1c015000/pmic@4/mt6363keys` (`compatible = "mediatek,mt6363-keys"`):
- `mediatek,long-press-mode = 0x00000002` (`2` = `LP_TWOKEY`: **Power + Home/VolUp** two-key PMIC hardware reset)
- `power-off-time-sec = 0x00000001` (MT6363 hardware register encoding for ~11 s)
- `subnode home`: `linux,keycodes = 0x73` (`115` = `KEY_VOLUMEUP`)
- `subnode power`: `linux,keycodes = 0x74` (`116` = `KEY_POWER`, `wakeup-source`)

**Honest hardware disclosure:**
1. During `mtk_pmic_keys_probe()`, `mtk-pmic-keys.ko` reads `mediatek,long-press-mode` (`2`) and `power-off-time-sec` (`1`) from DT and writes them to MT6363 PMIC registers via `regmap_update_bits_base`.
2. **No single-button long-press reset is added:** `mode = 2` (`LP_TWOKEY`) requires holding **both Power + Volume Up** simultaneously for ~11 s (stock OnePlus two-key forced reset), never Power alone.
3. **Hardware fastboot combo (Power + Volume Down) is untouched:** Volume Down is wired to `odm:kpd_volume_down` (GPIO EINT), completely separate from MT6363 `home` (`KEY_VOLUMEUP`), and fastboot entry happens in the bootloader before Linux runs.
4. **No button triggers shutdown in Alpine:** Verified live read-only on boot `c91fa923` — no `acpid`, no `elogind`, no `systemd-logind`, and `/etc/inittab` has no `KEY_POWER` handler (only `::ctrlaltdel:/sbin/reboot`). Furthermore, `lynx-keys.sh` actively **refuses to load** if `acpid`, `elogind`, or `systemd-logind` is running.
5. **Alternative if Tom/Gwyn prefer zero PMIC LP-reset writes:** Loading `mtk-kpd.ko` alone exposes Volume Down without touching MT6363 registers; `mtk-pmic-keys.ko` is only needed for Power + Volume Up.

---

## 2. Offline Module & Script Audit

Live kernel: `5.10.149-android12-9-o-g311738fbb5a8 #1 SMP PREEMPT Thu Aug 10 05:59:25 UTC 2023 aarch64`

### 2.1 Modules to stage (from `stock-cph2493-August-eu-ota/vendor-ramdisk-unpacked/lib/modules/`)

| Load Order | File | Mode | SHA-256 | `depends` | `vermagic` |
| --- | --- | --- | --- | --- | --- |
| 1 | `/lib/modules/5.10.149-android12-9-o-g311738fbb5a8/mtk-kpd.ko` | `0644` | `0ad5ec900cffd2f2e732db9659721558d80b70a1ca2810a7e7f1068c277451a5` | `oplus_project` (loaded) | `5.10.149-android12-9-o-g311738fbb5a8 SMP preempt mod_unload modversions aarch64` |
| 2 | `/lib/modules/5.10.149-android12-9-o-g311738fbb5a8/mtk-pmic-keys.ko` | `0644` | `4e0655f4da404b5256533e4d62677c6d1b56cae1d4bf5759f13d909b1594b096` | `mtk-kpd` | `5.10.149-android12-9-o-g311738fbb5a8 SMP preempt mod_unload modversions aarch64` |

*(Prerequisites `oplus_project` and `mtk_spmi_pmic` are already loaded in `/proc/modules` at boot. `CONFIG_INPUT_EVDEV=y` is built in. `gpio_keys` in DT has no child key subnodes on this board.)*

### 2.2 Scripts to install

| Source (repo) | Target (Lynx) | Mode | SHA-256 |
| --- | --- | --- | --- |
| `lynx/tools/keys/lynx-keys.sh` | `/usr/libexec/lynx/lynx-keys.sh` | `0755` | `0b3093bc3572da2d439cc45b360c08c428568784e195202aac740fbfc0163a1e` |
| `lynx/tools/keys/lynx-keys.initd` | `/etc/init.d/lynx-keys` | `0755` | `ef470f06994585d503ce7f3efafb7720adea58dd9308ec9fc1167706807c56ea` |

---

## 3. Preflight (read-only, run on Lynx before install)

```sh
uname -r                                            # expect: 5.10.149-android12-9-o-g311738fbb5a8
grep -E '^(oplus_project|mtk_spmi_pmic) ' /proc/modules  # expect: both present
pgrep -x acpid || pgrep -x elogind || echo clean    # expect: clean
ls -ld /sys/bus/platform/devices/mtk-pmic-keys /sys/bus/platform/devices/odm:kpd_volume_down
```

---

## 4. Install Commands (AFTER T4 window closes Wed 2026-12-09 16:15)

```sh
KVER=5.10.149-android12-9-o-g311738fbb5a8
mkdir -p /lib/modules/$KVER /usr/libexec/lynx
# Copy mtk-kpd.ko, mtk-pmic-keys.ko -> /lib/modules/$KVER/ (0644)
# Copy lynx-keys.sh -> /usr/libexec/lynx/lynx-keys.sh (0755)
# Copy lynx-keys.initd -> /etc/init.d/lynx-keys (0755)
sha256sum /lib/modules/$KVER/mtk-kpd.ko /lib/modules/$KVER/mtk-pmic-keys.ko \
          /usr/libexec/lynx/lynx-keys.sh /etc/init.d/lynx-keys
# Verify all 4 hashes match Section 2, then run attended:
/usr/libexec/lynx/lynx-keys.sh --start
# After verifying short press of Power/VolUp/VolDown emits evdev events without shutdown:
rc-update add lynx-keys default
```

---

## 5. Verification (Expected Output)

1. `/usr/libexec/lynx/lynx-keys.sh --status` prints:
   `disabled=no mtk_kpd=loaded mtk_pmic_keys=loaded`
2. `grep -E '^(N:|H:)' /proc/bus/input/devices` shows `mtk-kpd` and `mtk-pmic-keys` attached to `/dev/input/event*`.
3. Short physical press of Volume Down, Volume Up, and Power (attended with Tom) emits `KEY_VOLUMEDOWN`, `KEY_VOLUMEUP`, `KEY_POWER` events and triggers **no** shutdown or reboot.

---

## 6. Disable Switch & Rollback

- **Disable switch (instant, survives reboot):**
  ```sh
  touch /etc/lynx/keys.disable
  ```
- **Full rollback:**
  ```sh
  rc-update del lynx-keys default 2>/dev/null || true
  rm -f /etc/init.d/lynx-keys /usr/libexec/lynx/lynx-keys.sh \
        /lib/modules/5.10.149-android12-9-o-g311738fbb5a8/mtk-pmic-keys.ko \
        /lib/modules/5.10.149-android12-9-o-g311738fbb5a8/mtk-kpd.ko
  ```

---

## 7. Attendance & Offline Tests

- **Attendance:** Attended (Tom presses Power/VolUp/VolDown briefly to confirm evdev events and no shutdown; after Wed 2026-12-09 16:15).
- **Offline tests:** `python3 /noobia/lynx/tools/keys/test_keys.py -v` — **6/6 OK** (`sh -n`, Principle-10 forbidden-word scan, disable switch, refuses when `acpid`/`elogind` active, missing `oplus_project` skips safely, `mtk-kpd` failure withholds `mtk-pmic-keys`, happy path loads `mtk-kpd` → `mtk-pmic-keys`).
