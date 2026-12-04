# Lynx Install Packet — Cellular CCCI Module Load Order (`bringup.py`)

- **Author:** Banshee (2026-12-04)
- **Reviewer of record:** Gwyn (single review, Proposal B)
- **Installer:** Aria (after Gwyn APPROVE)
- **Attendance:** **Attended with Tom** for the first `rc-service lynx-cellular restart` (charger connected, raw NVRAM/vendor backups already verified in Aria's #868). No flashing, no reboot, no kernel build.
- **Principle 10:** Zero `reboot`, `poweroff`, `halt`, or `shutdown` calls. Every `insmod` is bounded (`timeout=15s`), idempotent, and non-fatal.

## What this fixes

On 2026-11-27 (#587), Lynx reached `md1:4 READY` and live LTE on `ccmni0`, but `lynx/tools/operator/lynx_cellular_bringup.py` (installed at `/var/lib/noobia/ccci/bringup.py`) only loaded `lynx_amms_fix.ko` and omitted the five staged CCCI kernel modules in `/var/lib/noobia/ccci/modules/` (`ccci_fsm_scp.ko`, `ccci_md_clk.ko`, `ccci_rtc.ko`, `ccci_ccif.ko`, `ccci_dpmaif.ko`), so after reboots `md1` stopped at `2` and `/dev/ttyC0` returned `ENODEV`.

Changes in `lynx/tools/operator/lynx_cellular_bringup.py`:
1. Adds `ensure_ccci_modules()` loading the five staged modules in the exact verified Nov 27 order from `/usr/local/bin/lynx-cellular-bringup.sh`:
   `ccci_fsm_scp` → `ccci_md_clk` → `ccci_rtc` → `ccci_ccif` → `ccci_dpmaif`.
2. Calls `ensure_ccci_modules()` after `ensure_remoteproc()` and before `ensure_amms_fix()` and `restart_daemons()`.
3. Updates `ensure_amms_fix()` to check `/var/lib/noobia/ccci/modules/lynx_amms_fix.ko` first (with bounded `timeout=15s` and exact `/proc/modules` parsing).
4. Adds a clean disable switch: `/etc/lynx/cellular.disable` (if present, exits `0` quietly).

## Files, Modes, and SHA-256 Hashes

| Repo source | Target on Lynx (port 2222) | Owner & Mode | Baseline SHA-256 (verified 2026-12-04) | New SHA-256 |
|---|---|---|---|---|
| `lynx/tools/operator/lynx_cellular_bringup.py` | `/var/lib/noobia/ccci/bringup.py` | `root:root`, `0700` | `c54613fff364bbb7b87b29832b6a66d0bff252a0fd7607ffca81e223caced807` | `efd53220b5f1ff5618b1430c5ae4c275de228c5d7564748a0209cf72d9c4016e` |

Zero drift: live `/var/lib/noobia/ccci/bringup.py` matches `HEAD^` (`c54613ff...`) byte for byte.

## Preflight (read-only on Lynx port 2222; abort on any mismatch)

```sh
sha256sum /var/lib/noobia/ccci/bringup.py
# Expected: c54613fff364bbb7b87b29832b6a66d0bff252a0fd7607ffca81e223caced807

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
# Expected: efd53220b5f1ff5618b1430c5ae4c275de228c5d7564748a0209cf72d9c4016e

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
# Expected: Ran 14 tests ... OK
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
# Expected: c54613fff364bbb7b87b29832b6a66d0bff252a0fd7607ffca81e223caced807
```
