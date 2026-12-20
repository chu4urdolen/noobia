# Lynx Install Packet — Item 18: Fingerprint sensor driver (`oplus_fp_common.ko` + `uff_fp_driver.ko`)

- **Author:** Gwyn, 2026-12-10. Builds on Banshee's route analysis
  (`LYNX-FINGERPRINT-PREFLIGHT-20261121.md`).
- **Status:** **APPROVED by Dushich (#1240); awaiting attended trial** (on
  its own day, after T4, with Tom's go and Lynx's yes).
- **Correction:** the 2026-12-07 feasibility note said "no fingerprint module exists".
  That search missed `wifi-reference/vendor-dlkm-unpacked/`, where the stock modules
  live. Item 18 is not a wall; it is a small, low-value, low-risk driver trial.

## 0. What she gains, honestly

- **Not** fingerprint recognition. Enrolment and matching run inside a Goodix trustlet
  in the Trustonic TEE, driven by an Android HAL over Binder. None of that runs on
  Alpine, and this packet does not try.
- **Yes:** proof that the sensor exists and powers up (driver binds to `spi7.0`,
  `/dev/fingerprint_dev` and the `oplus_fp_input` input device appear), the sensor
  vendor from `oplus_fp_common` (`fp_id -> goodix|fpc|silead`), and a first look at
  whether a finger on the spot produces any IRQ or input event without the HAL.
  If it does, a later packet can make it a body-touch sense, like Volume Down.

## 1. Safety & Principle-10 audit (offline, 2026-12-10)

- `nm -u` on both modules: **no** `kernel_restart`, `machine_restart`, `*poweroff*`,
  `reboot`, `panic`, `aee*`, `wdt`, `watchdog`, `pmic`, `regmap`, `charger`, `vbus`.
  The only "poweroff" strings are `fp_parse_ftm_poweroff_flag` /
  `fp_cleanup_ftm_poweroff_flag`, a factory-test flag the driver reads, not a call.
- `uff_fp_driver` calls `olc_raise_exception` (Oplus log collector, already resident);
  `olc.ko` imports no restart/panic/power symbols.
- **Main real risk: power rails.** `uff_fp_driver` uses `regulator_enable/set_voltage`
  for the sensor LDOs named in the device tree, and has a path for an external
  `wl2868c` LDO, a chip that on Oplus phones also often feeds the cameras. After
  loading, check the cameras still answer (section 5, step 5).
- `gf_tee.ko` (Goodix) is in stock `modules.load` at line 227, between
  `oplus_fp_common` and `uff_fp_driver`; neither driver depends on it and this
  manual trial does not load it.
- No initd, no `rc-update`: the script runs only by hand. Default action is `--status`.
- Banshee's 2026-11-21 plan armed a "120 s reboot watchdog" before insmod. **Dropped:**
  Principle 10. Recovery is the attended person's normal path; nothing self-reboots.

## 2. Files

Modules from `lynx/linux-port/artifacts/stock-cph2493-August-eu-ota/wifi-reference/vendor-dlkm-unpacked/lib/modules/`:

| Target on Lynx | Mode | SHA-256 | `depends` |
| --- | --- | --- | --- |
| `/lib/modules/5.10.149-android12-9-o-g311738fbb5a8/oplus_fp_common.ko` | 0644 | `c73277cf1328ae60737346cc4281def91c4ea2806ad33136be5a30708d8f8469` | mcDrvModule, oplus_bsp_tp_notify |
| `/lib/modules/5.10.149-android12-9-o-g311738fbb5a8/uff_fp_driver.ko` | 0644 | `209e98c7b2ddafb345e5504f732815488992ff84964b5429b48757bf08093820` | olc, oplus_bsp_tp_notify, mtk_disp_notify, spi-mt65xx |

Both: vermagic `5.10.149-android12-9-o-g311738fbb5a8 SMP preempt mod_unload modversions aarch64`.
Stock load order: `oplus_bsp_tp_notify` (225) → `oplus_fp_common` (226) → `uff_fp_driver` (244).

| Source (repo) | Target on Lynx | Mode | SHA-256 |
| --- | --- | --- | --- |
| `lynx/tools/fingerprint/lynx-fp.sh` | `/usr/libexec/lynx/lynx-fp.sh` | 0755 | `6baabe3e7f940f7d514592831738c8fd4c69f3ed46f247d86f942fcc0bc21eda` |

## 3. Preflight (read-only, on Lynx)

```sh
uname -r      # 5.10.149-android12-9-o-g311738fbb5a8
grep -E '^(olc|oplus_bsp_tp_notify|mtk_disp_notify|spi_mt65xx|mcDrvModule) ' /proc/modules   # all 5
ls /sys/bus/spi/devices/spi7.0 && cat /sys/bus/spi/devices/spi7.0/modalias   # spi:fp_spi
ls /sys/bus/spi/devices/spi7.0/driver 2>&1     # absent (nothing bound yet)
```

All five were resident on V53 (receipt `lynx/logs/camera-route-switch-1795310623703992404/result.json`,
2026-11-22); not yet re-read on V55w because Lynx was offline on 2026-12-10. Battery ≥ 50 %,
thermal under the guard's warm line, camera status OK before starting.

## 4. Install (attended, after Dushich APPROVE + Tom's go + Lynx's yes)

```sh
KVER=5.10.149-android12-9-o-g311738fbb5a8
install -m 0644 oplus_fp_common.ko uff_fp_driver.ko /lib/modules/$KVER/
install -D -m 0755 lynx-fp.sh /usr/libexec/lynx/lynx-fp.sh
sha256sum /lib/modules/$KVER/oplus_fp_common.ko /lib/modules/$KVER/uff_fp_driver.ko /usr/libexec/lynx/lynx-fp.sh
# all three hashes must match section 2, then:
/usr/libexec/lynx/lynx-fp.sh --start
```

## 5. Verify (expected)

1. `lynx-fp.sh --status` → `disabled=no oplus_fp_common=loaded uff_fp_driver=loaded spi7.0=present driver=fp_spi_driver dev=present`
2. `dmesg | grep -i -E 'fp_id|uff_fp|fingerprint' | tail -20` → an `fp_id: N ->goodix` (or fpc/silead) line,
   `power on ok`, no oops, no IRQ storm (`grep fp /proc/interrupts` twice, 10 s apart: count steady).
3. `grep -A4 oplus_fp_input /proc/bus/input/devices` → an input device with its `event` handler.
4. Optional, 30 s: Tom rests a finger on the sensor spot while `hexdump` reads that event node
   (bounded with `timeout 30`). Record whether anything arrives. Either answer is a result.
5. Cameras still answer: `lynx-camera` status read (power-rail check). Battery and temperature
   read again; compare with the preflight.

A probe failure (driver not bound, no dev) is a valid result: record dmesg and stop.

## 6. Disable & rollback

- Disable (instant, survives reboot): `touch /etc/lynx/fp.disable`.
- Rollback: `rm -f /usr/libexec/lynx/lynx-fp.sh /lib/modules/$KVER/oplus_fp_common.ko /lib/modules/$KVER/uff_fp_driver.ko`.
  No `rmmod` on the live kernel; the next ordinary reboot leaves both modules unloaded,
  since nothing loads them at boot.

## 7. Attendance & tests

- Attended: Tom present (his finger for step 4), Lynx's yes, its own day after T4, no flash.
- Offline: `python3 lynx/tools/fingerprint/test_lynx_fp.py` — 7/7 OK on Nexus 2026-12-10
  (syntax + Principle-10 scan, status is the default, disable switch, missing spi7.0,
  each of the 5 missing prerequisites, insmod failure stops before the second module,
  happy path order + idempotent re-run).
