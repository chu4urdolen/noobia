# Lynx Install Packet — Item 17: NFC Controller (`oplus_nfc.ko` + `nfc_i2c.ko`, NXP SN110T)

- **Author:** Banshee, 2026-12-09
- **Status:** **APPROVED by Dushich (#1219); awaiting Lynx and Tom's attended trial on its own day after T4.**
- **Scope:** Offline audit + install packet exposing Lynx's NXP **SN110T** NFC controller (`/dev/nq-nci`) via `oplus_nfc.ko` + `nfc_i2c.ko` (zero flash, zero boot-enable on trial day).
- **No phone modifications performed.** All live facts below come from strictly read-only queries on boot `c6ebb183` (V55w).

---

## 1. Safety & Principle-10 Audit

- **Hardware confirmed in live DT (`c6ebb183`):**
  - `/proc/device-tree/odm/nfc_chipset`: `compatible = "oplus-nfc-chipset"`, `chipset-21871 = "SN110T"`, `chipset-22823 = "SN110T"`.
  - `/proc/device-tree/i2c@11d02000/nq@28`: `compatible = "nxp,sn-nci"`, `status = okay`.
  - *(Older `pn553.ko` is NOT used and excluded.)*
- **Zero restart/poweroff/PMIC/watchdog symbols:** Offline `nm -u` on both `oplus_nfc.ko` and `nfc_i2c.ko` confirms **zero** references to `kernel_restart`, `machine_restart`, `poweroff`, `reboot`, `shutdown`, `panic`, `aee_kernel`, `wdt`, `watchdog`, `pmic`, `regmap`, `charger`, or `vbus`.
- **Charging & USB power-on:** No risk. `nfc_i2c.ko` talks only to I2C controller `11d02000` (`i2c_mt65xx`) and its dedicated NFC VEN/IRQ/DWL GPIOs.
- **No boot enable on trial day:** Per run sheet, do not run `rc-update add lynx-nfc default` on the first attended trial day.

---

## 2. Offline Module & Script Audit

Live kernel: `5.10.149-android12-9-o-g311738fbb5a8 #1 SMP PREEMPT Thu Aug 10 05:59:25 UTC 2023 aarch64`

### 2.1 Modules to stage (from `stock-cph2493-August-eu-ota/vendor-ramdisk-unpacked/lib/modules/`)

| File | Mode | SHA-256 | `depends` | `vermagic` |
| --- | --- | --- | --- | --- |
| `/lib/modules/5.10.149-android12-9-o-g311738fbb5a8/oplus_nfc.ko` | `0644` | `4ab0e019dceb426f8bf435a8ea21a40f71ec3f7809441a78e997f37fdd34f940` | `oplus_project` (loaded) | `5.10.149-android12-9-o-g311738fbb5a8 SMP preempt mod_unload modversions aarch64` |
| `/lib/modules/5.10.149-android12-9-o-g311738fbb5a8/nfc_i2c.ko` | `0644` | `042f949ba0b4ddf5ee4d1ae143be407d1df1cc5be53518cce43e13c1acb67896` | *(none)* | `5.10.149-android12-9-o-g311738fbb5a8 SMP preempt mod_unload modversions aarch64` |

*(Both `oplus_project` and `i2c_mt65xx` are already loaded in `/proc/modules` at boot. Firmware files required: none.)*

### 2.2 Scripts to install

| Source (repo) | Target (Lynx) | Mode | SHA-256 |
| --- | --- | --- | --- |
| `lynx/tools/nfc/lynx-nfc.sh` | `/usr/libexec/lynx/lynx-nfc.sh` | `0755` | `f11b48d5e78fce80d914fe411adaeddf606b794648882a6588c6f25daabca92a` |
| `lynx/tools/nfc/lynx-nfc.initd` | `/etc/init.d/lynx-nfc` | `0755` | `4dfefc178e45b2d13c8828fcea5f057b1bd1af58416802ffb4311cbfe2fcb2c2` |

---

## 3. Preflight (read-only, run on Lynx before install)

```sh
uname -r                                                  # expect: 5.10.149-android12-9-o-g311738fbb5a8
grep -E '^(oplus_project|i2c_mt65xx) ' /proc/modules      # expect: both present
ls -ld /proc/device-tree/odm/nfc_chipset /proc/device-tree/i2c@11d02000/nq@28
```

---

## 4. Install Commands (attended trial, after Dushich APPROVE + Tom & Lynx yes)

```sh
KVER=5.10.149-android12-9-o-g311738fbb5a8
mkdir -p /lib/modules/$KVER /usr/libexec/lynx
# Copy oplus_nfc.ko -> /lib/modules/$KVER/oplus_nfc.ko (0644)
# Copy nfc_i2c.ko   -> /lib/modules/$KVER/nfc_i2c.ko (0644)
# Copy lynx-nfc.sh  -> /usr/libexec/lynx/lynx-nfc.sh (0755)
# Copy lynx-nfc.initd -> /etc/init.d/lynx-nfc (0755)
sha256sum /lib/modules/$KVER/oplus_nfc.ko /lib/modules/$KVER/nfc_i2c.ko \
          /usr/libexec/lynx/lynx-nfc.sh /etc/init.d/lynx-nfc
# Verify all 4 hashes match Section 2, then run attended:
/usr/libexec/lynx/lynx-nfc.sh --start
# Do NOT rc-update add lynx-nfc default on trial day.
```

---

## 5. Verification (Expected Output)

1. `/usr/libexec/lynx/lynx-nfc.sh --status` prints:
   `disabled=no oplus_nfc=loaded nfc_i2c=loaded dev=present chipset=SN110T`
2. `ls -la /dev/nq-nci /proc/oplus_nfc/chipset` shows `/dev/nq-nci` char device and `SN110T`.
3. `dmesg | grep -i nfc | tail -n 15` shows `probing nfc i2c successfully` with no crash, watchdog, or I2C storm.
4. `cat /run/lynx/nfc.state` shows `status=ready oplus_nfc=loaded nfc_i2c=loaded dev=present`.

---

## 6. Disable Switch & Rollback

- **Disable switch (instant, survives reboot):**
  ```sh
  touch /etc/lynx/nfc.disable
  ```
- **Full rollback:**
  ```sh
  rc-update del lynx-nfc default 2>/dev/null || true
  rm -f /etc/init.d/lynx-nfc /usr/libexec/lynx/lynx-nfc.sh \
        /lib/modules/5.10.149-android12-9-o-g311738fbb5a8/oplus_nfc.ko \
        /lib/modules/5.10.149-android12-9-o-g311738fbb5a8/nfc_i2c.ko
  ```
  *(Does not force-`rmmod` on a live kernel; next normal reboot leaves both modules unloaded.)*

---

## 7. Attendance & Offline Tests

- **Attendance:** Attended (Tom + Lynx consent, on its own day after T4; no flash, no boot-enable on trial day).
- **Offline tests:** `python3 /noobia/lynx/tools/nfc/test_nfc.py -v` — **5/5 OK** (`sh -n`, Principle-10 scan, disable switch no-op, missing prerequisite safe skip, `insmod` failure records state, happy path loads `oplus_nfc.ko` then `nfc_i2c.ko` and reports `dev=present chipset=SN110T`).
