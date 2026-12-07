# Lynx Install Packet — Item 16: GNSS / GPS Kernel Modules (`connscp`, `gps_scp`, `gps_pwr`, `gps_drv_dl_v050`)

- **Author:** Banshee, 2026-12-07
- **Status:** **READY FOR REVIEW — DO NOT INSTALL BEFORE T4 48-HOUR WINDOW ENDS (Wed 2026-12-09 ~16:15 EET).**
- **Scope:** Offline audit + on-demand install packet for the 4 MediaTek GNSS kernel modules, grounded in the October 29–30 (`v50-gnss-*`, `v52-gnss-*`) and November 18 (`v53-gnss-*`) hardware trials.
- **On-demand design (OFF at boot):** GNSS RF draws extra PMIC power and heat. This service is intentionally **not** added to the `default` OpenRC runlevel; it loads on demand behind a power/thermal safety gate (`capacity >= 35%`, `battery_temp <= 40.0 °C`, zero gauge errors).

---

## 1. Evidence from October/November NMEA Trials (Offline Receipts)

1. **Oct 29 raw open (`v50-gnss-open-1793306208339440038/result.json`):** Opening `/dev/gpsdl0` directly without `mnld` returned `CLOSED` / `-EINVAL` (0 bytes).
2. **Oct 30 & Nov 18 `mnld` sandbox trials (`v52-gnss-mnld-1793367608289346792/result.json`, `v53-gnss-mnld-1795036478235543099/result.json`):**
   - Loading the 4 modules in exact order created all 5 device nodes: `/dev/gpsdl0`, `/dev/gpsdl1`, `/dev/gps_emi`, `/dev/gps_pwr`, `/dev/gps2scp`.
   - Running stock `mnld` (`0bee0bb9...`) via `stage_august_gnss_bundle.py` + `trial_v52_gnss_mnld.py` produced **108 valid NMEA 0183 sentences** (`GNGGA: 12`, `GNGSA: 72`, `GNRMC: 12`, `GNVTG: 12`, **0 invalid checksums**).
   - `gga_fix_quality=0` indoors (expected without sky view) — an outdoor sky-view fix trial with Tom is Phase 2.
3. **Prerequisites already loaded on live Lynx (boot `c91fa923`, read-only):** `conninfra`, `connadp`, `scp`, `mtk_tinysys_ipi` are all already loaded in `/proc/modules`.

---

## 2. Offline Module & Script Audit

Live kernel: `5.10.149-android12-9-o-g311738fbb5a8 #1 SMP PREEMPT Thu Aug 10 05:59:25 UTC 2023 aarch64`

### 2.1 Modules to stage (from `stock-cph2493-August-eu-ota/wifi-reference/vendor-dlkm-unpacked/lib/modules/`)

| Load Order | File | Mode | SHA-256 | `depends` | `vermagic` |
| --- | --- | --- | --- | --- | --- |
| 1 | `/lib/modules/5.10.149-android12-9-o-g311738fbb5a8/connscp.ko` | `0644` | `08362f51e403b9346b09f861d49d49322dbce0280bb0a6d16707ad4d848c2e19` | `scp,mtk_tinysys_ipi,connadp` (loaded) | `5.10.149-android12-9-o-g311738fbb5a8 SMP preempt mod_unload modversions aarch64` |
| 2 | `/lib/modules/5.10.149-android12-9-o-g311738fbb5a8/gps_scp.ko` | `0644` | `c754243c2b9530ade5697493783f57ebc5777f55ef5d216f38308cb30d433644` | `connscp` | `5.10.149-android12-9-o-g311738fbb5a8 SMP preempt mod_unload modversions aarch64` |
| 3 | `/lib/modules/5.10.149-android12-9-o-g311738fbb5a8/gps_pwr.ko` | `0644` | `662804395353184953dba5358cd093033e2c3323aa5d6a1ef0abc171c33c89b3` | `connadp` (loaded) | `5.10.149-android12-9-o-g311738fbb5a8 SMP preempt mod_unload modversions aarch64` |
| 4 | `/lib/modules/5.10.149-android12-9-o-g311738fbb5a8/gps_drv_dl_v050.ko` | `0644` | `4e1dc2256a6985cb62e6ee5da072e3aa28b192f9193ff2b3d1a9c7bb3d41cf34` | `conninfra` (loaded) | `5.10.149-android12-9-o-g311738fbb5a8 SMP preempt mod_unload modversions aarch64` |

### 2.2 Scripts to install

| Source (repo) | Target (Lynx) | Mode | SHA-256 |
| --- | --- | --- | --- |
| `lynx/tools/gnss/lynx-gnss-modules.sh` | `/usr/libexec/lynx/lynx-gnss-modules.sh` | `0755` | `20a5ac27c160f8978eda6e5db4fa7b243618cd11ff33239ea65f65204e5102a0` |
| `lynx/tools/gnss/lynx-gnss-modules.initd` | `/etc/init.d/lynx-gnss-modules` | `0755` | `e4c28c5291ba50d4b8f6f77d38c34a5125f765e918363895202b5615cad3be73` |

---

## 3. Risk Analysis (Power, Thermal, Charging, Wi-Fi/BT Coexistence)

1. **Charging & USB power-on:** No risk (`connscp`/`gps_*` do not touch `mt6375_charger` or USB).
2. **Power & thermal gate:** `lynx-gnss-modules.sh` enforces `capacity >= 35%`, `battery_temp <= 40000 mC`, and zero gauge errors before loading any module (matching `LYNX-GNSS-FIX-TRIAL-READINESS-20261121.md` §4).
3. **Wi-Fi/BT coexistence:** `gps_drv_dl_v050` shares `conninfra` with Wi-Fi and BT; proven safe in the Nov 18 `v53-gnss-link` and `v53-gnss-mnld` trials while Wi-Fi stayed up. Still: run Phase 1 on a separate day from the USB/BT attended trials.
4. **Phase 2 (`mnld` outdoor fix):** Userspace `mnld` requires the staged Bionic bundle (`stage_august_gnss_bundle.py`, 17.9 MB in `/run/lynx-gnss-static`) and clear sky view; kept separate from Phase 1 module staging.

---

## 4. Preflight (read-only, run on Lynx before install)

```sh
uname -r                                                            # expect: 5.10.149-android12-9-o-g311738fbb5a8
grep -E '^(conninfra|connadp|scp|mtk_tinysys_ipi) ' /proc/modules   # expect: all 4 present
cat /sys/bus/i2c/devices/7-0055/battery_snapshot                    # expect: temp<=40000, cap>=35, errors=0
```

---

## 5. Install Commands (AFTER T4 window closes Wed 2026-12-09 16:15)

```sh
KVER=5.10.149-android12-9-o-g311738fbb5a8
mkdir -p /lib/modules/$KVER /usr/libexec/lynx
# Copy connscp.ko, gps_scp.ko, gps_pwr.ko, gps_drv_dl_v050.ko -> /lib/modules/$KVER/ (0644)
# Copy lynx-gnss-modules.sh -> /usr/libexec/lynx/lynx-gnss-modules.sh (0755)
# Copy lynx-gnss-modules.initd -> /etc/init.d/lynx-gnss-modules (0755)
sha256sum /lib/modules/$KVER/connscp.ko /lib/modules/$KVER/gps_scp.ko \
          /lib/modules/$KVER/gps_pwr.ko /lib/modules/$KVER/gps_drv_dl_v050.ko \
          /usr/libexec/lynx/lynx-gnss-modules.sh /etc/init.d/lynx-gnss-modules
# Verify all 6 hashes match Section 2, then run attended on-demand (do NOT rc-update add):
/usr/libexec/lynx/lynx-gnss-modules.sh --start
```

---

## 6. Verification (Expected Output)

1. `/usr/libexec/lynx/lynx-gnss-modules.sh --status` prints:
   `disabled=no loaded=connscp,gps_scp,gps_pwr,gps_drv_dl_v050`
2. `ls -la /dev/gpsdl0 /dev/gpsdl1 /dev/gps_emi /dev/gps_pwr /dev/gps2scp` shows all 5 nodes present.
3. `cat /run/lynx/gnss-modules.state` shows `status=ready modules=loaded nodes=gpsdl0,gpsdl1,gps_emi,gps_pwr,gps2scp`.
4. Phase 2 (outdoor attended trial with Tom): stage `mnld` bundle and verify valid `$GNGGA` fix quality `>= 1` + `$GNRMC` status `A`.

---

## 7. Disable Switch & Rollback

- **Disable switch (prevents the next load and survives reboot; already-loaded modules stay until a normal restart):**
  ```sh
  touch /etc/lynx/gnss.disable
  ```
- **Full rollback:**
  ```sh
  rm -f /etc/init.d/lynx-gnss-modules /usr/libexec/lynx/lynx-gnss-modules.sh \
        /lib/modules/5.10.149-android12-9-o-g311738fbb5a8/gps_drv_dl_v050.ko \
        /lib/modules/5.10.149-android12-9-o-g311738fbb5a8/gps_pwr.ko \
        /lib/modules/5.10.149-android12-9-o-g311738fbb5a8/gps_scp.ko \
        /lib/modules/5.10.149-android12-9-o-g311738fbb5a8/connscp.ko
  ```

---

## 8. Attendance & Offline Tests

- **Attendance:** Phase 1 lightly attended (SSH after Wed 2026-12-09 16:15, separate day from USB/BT trials); Phase 2 outdoor fix trial attended with Tom.
- **Offline tests:** `python3 /noobia/lynx/tools/gnss/test_gnss_modules.py -v` — **5/5 OK** (`sh -n`, Principle-10 scan, disable switch, missing `conninfra` safe skip, warm/low-battery/gauge-error refusal, strict 4-module load order + 5 device nodes).
