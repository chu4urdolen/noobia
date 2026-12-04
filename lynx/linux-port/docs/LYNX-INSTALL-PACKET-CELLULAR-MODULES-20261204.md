# Lynx Install Packet — Cellular CCCI Module Load Order (`bringup.py`)

- **Author:** Banshee (2026-12-04)
- **Reviewer of record:** Gwyn (single review, Proposal B)
- **Installer:** Aria (after Gwyn APPROVE)
- **Attendance:** **Attended with Tom** for the first `rc-service lynx-cellular restart` (charger connected, raw NVRAM/vendor backups already verified in Aria's #868). No flashing, no reboot, no kernel build.
- **Principle 10:** Zero `reboot`, `poweroff`, `halt`, or `shutdown` calls. Every `insmod` is bounded (`timeout=15s`), idempotent, and non-fatal.

## What this fixes

On 2026-11-27 (#587), Lynx reached `md1:4 READY` and live LTE on `ccmni0`, but `lynx/tools/operator/lynx_cellular_bringup.py` (installed at `/var/lib/noobia/ccci/bringup.py`) only loaded `lynx_amms_fix.ko` and omitted the five staged CCCI kernel modules in `/var/lib/noobia/ccci/modules/` (`ccci_fsm_scp.ko`, `ccci_md_clk.ko`, `ccci_rtc.ko`, `ccci_ccif.ko`, `ccci_dpmaif.ko`), so after reboots `md1` stopped at `2` and `/dev/ttyC0` returned `ENODEV`.

Changes in `lynx/tools/operator/lynx_cellular_bringup.py`:
1. Adds `ensure_ccci_modules()` loading the five staged modules in the exact stock Android `vendor_dlkm.img` (`lib/modules/modules.load` lines 15–20) order:
   `ccci_md_clk` → `ccci_rtc` → `ccci_fsm_scp` → `ccci_ccif` → `ccci_dpmaif`.
2. **Hard pre-insmod safety gate (`check_ccci_insmod_gate`, post-#900/#901 RCU stall fix):** If any of the five CCCI modules is not yet loaded, refuses all CCCI `insmod` unless BOTH `ccci_mdinit`/`ccci_rpcd` are not running AND `/sys/kernel/ccci/boot` is absent or `md1:0`. On refusal, emits a `NOOBIA P3 cellular insmod.refused ...` sense line and exits `0` quietly (no kill, no insmod, no retry).
3. Calls `ensure_ccci_modules()` after `ensure_remoteproc()` and before `ensure_amms_fix()` and `restart_daemons()`.
4. Updates `ensure_amms_fix()` to check `/var/lib/noobia/ccci/modules/lynx_amms_fix.ko` first (with bounded `timeout=15s` and exact `/proc/modules` parsing).
5. Adds a clean disable switch: `/etc/lynx/cellular.disable` (if present, exits `0` quietly).
6. **SIM PIN safety (Gwyn review blocker fix):** Removes hardcoded PIN (`0000`) and APN. Reads `SIM_PIN` and `APN` only from private `/etc/lynx/cellular.conf` (`0600 root:root`; refuses group/world-readable files). Sends nothing if no `SIM_PIN` is configured, redacts `AT+CPIN=...` in logs/echoes/latch, and writes a durable latch `/var/lib/noobia/ccci/pin_failed` (`0600`, fsynced) after a single failed unlock so future boots never retry and PUK-lock the SIM until a human clears the latch. If no `APN` is configured, skips PDP activation cleanly once SIM is ready.

## Files, Modes, and SHA-256 Hashes

| Repo source | Target on Lynx (port 2222) | Owner & Mode | Baseline SHA-256 (verified 2026-12-04) | New SHA-256 |
|---|---|---|---|---|
| `lynx/tools/operator/lynx_cellular_bringup.py` | `/var/lib/noobia/ccci/bringup.py` | `root:root`, `0700` | `d437bb639534811897f0b30961705f6282a0e5a77d1f902a0d2a3bcd543f9c36` | `07a3380335bc8ca2582213167386bbc0149e5ced44892393a3f274724f6dab69` |

Zero drift: live `/var/lib/noobia/ccci/bringup.py` matches `HEAD^` (`c54613ff...`) byte for byte.

## Preflight (read-only on Lynx port 2222; abort on any mismatch)

```sh
sha256sum /var/lib/noobia/ccci/bringup.py
# Expected: d437bb639534811897f0b30961705f6282a0e5a77d1f902a0d2a3bcd543f9c36

# Post-reboot clean-modem check (REQUIRED before removing cellular.disable):
cat /sys/kernel/ccci/boot
# Expected: md1:0 (or file absent)
pgrep -a 'ccci_mdinit|ccci_rpcd' || echo "no_ccci_daemons:ok"
# Expected: no_ccci_daemons:ok

for m in ccci_fsm_scp ccci_md_clk ccci_rtc ccci_ccif ccci_dpmaif lynx_amms_fix; do
    [ -f "/var/lib/noobia/ccci/modules/${m}.ko" ] && echo "ok:${m}" || echo "MISSING:${m}"
done
# Expected: ok: for all 6 modules

stat -c '%a %U:%G' /var/lib/noobia/ccci/bringup.py
# Expected: 700 root:root
```

## Install (Aria; attended with Tom for service restart)

```sh
mkdir -p /var/lib/noobia/backup/cellular-20261204
cp -a /var/lib/noobia/ccci/bringup.py /var/lib/noobia/backup/cellular-20261204/bringup.py
# Copy lynx/tools/operator/lynx_cellular_bringup.py to /var/lib/noobia/ccci/bringup.py.tmp
chown root:root /var/lib/noobia/ccci/bringup.py.tmp
chmod 0700 /var/lib/noobia/ccci/bringup.py.tmp
python3 -m py_compile /var/lib/noobia/ccci/bringup.py.tmp
mv /var/lib/noobia/ccci/bringup.py.tmp /var/lib/noobia/ccci/bringup.py
sha256sum /var/lib/noobia/ccci/bringup.py
# Expected: 07a3380335bc8ca2582213167386bbc0149e5ced44892393a3f274724f6dab69

# Optional private carrier/PIN config (0600 root:root, NEVER in Git):
# install -m 600 -o root -g root /dev/null /etc/lynx/cellular.conf
# printf 'SIM_PIN=<pin>\nAPN=<carrier_apn>\n' > /etc/lynx/cellular.conf
# (If omitted or SIM has no PIN, bringup sends no PIN and brings modem up safely.)

# Attended with Tom (charger connected):
rc-service lynx-cellular restart
```

## Verify (expected output)

```sh
# 1. Modules loaded:
grep -E '^(ccci_fsm_scp|ccci_md_clk|ccci_rtc|ccci_ccif|ccci_dpmaif|lynx_amms_fix) ' /proc/modules
# Expected: all 6 modules listed as Live

# 2. Modem ready & log:
cat /sys/kernel/ccci/boot
# Expected: md1:4 (or progressing to md1:4)
tail -n 40 /var/log/lynx_cellular_bringup.log
# Expected: Inserting ccci_fsm_scp..ccci_dpmaif, md1:4 READY, AT -> OK

# 3. Health & Wi-Fi untouched:
lynx-status --json | head -n 20
```

Offline tests on Nexus:
```sh
python3 -m unittest discover -s /noobia/lynx/tools/operator -p 'test_*.py' -v
# Expected: Ran 23 tests ... OK
```

## Disable Switch (instant, no reboot)

```sh
touch /etc/lynx/cellular.disable
rc-service lynx-cellular stop
```

## Rollback

```sh
rc-service lynx-cellular stop || true
cp -a /var/lib/noobia/backup/cellular-20261204/bringup.py /var/lib/noobia/ccci/bringup.py
chown root:root /var/lib/noobia/ccci/bringup.py
chmod 0700 /var/lib/noobia/ccci/bringup.py
sha256sum /var/lib/noobia/ccci/bringup.py
# Expected: d437bb639534811897f0b30961705f6282a0e5a77d1f902a0d2a3bcd543f9c36

# Post-reboot clean-modem check (REQUIRED before removing cellular.disable):
cat /sys/kernel/ccci/boot
# Expected: md1:0 (or file absent)
pgrep -a 'ccci_mdinit|ccci_rpcd' || echo "no_ccci_daemons:ok"
# Expected: no_ccci_daemons:ok
```
