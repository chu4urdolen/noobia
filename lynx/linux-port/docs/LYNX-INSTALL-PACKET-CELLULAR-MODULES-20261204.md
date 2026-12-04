# Lynx Install Packet — Cellular CCCI Module Load Order (`bringup.py`)

- **Author:** Banshee (2026-12-04 / 2026-12-05)
- **Reviewer of record:** Dushich (single review, Proposal B)
- **Installer:** Aria (after Dushich APPROVE)
- **Attendance:** **Attended with Tom** for the first `rc-service lynx-cellular restart` (charger connected, raw NVRAM/vendor backups already verified in Aria's #868). No flashing, no reboot, no kernel build.
- **Principle 10:** Zero `reboot`, `poweroff`, `halt`, or `shutdown` calls. Every `insmod` is bounded (`timeout=15s`), idempotent, and non-fatal.

## Rev 4 (2026-12-05, Gwyn; reviewer Dushich)

Live on Lynx since 01:35 (#908) is `15585a5e` (8e9f222). After a clean reboot it registered and got a PDP
address, but `ccmni0` received nothing (#909): `ccci_dpmaif` failed with *Unknown symbol
dvfsrc_get_required_opp_peak_bw*, because only the display stack loaded `mtk_dvfsrc`, ~65 s later (#910).
Stock Android loads `mtk-dvfsrc.ko` and `mtk-dvfsrc-regulator.ko` in the first-stage ramdisk, before the
CCCI modules. Rev 4:

- loads `mtk_dvfsrc` and `mtk_dvfsrc_regulator` (from `/usr/local/lib/lynx-display/modules/`, skipped if
  already loaded; the display bootstrap also skips loaded modules) before the CCCI modules, still only at md1:0;
- emits `NOOBIA P3 cellular data_path.missing` if `ccci_dpmaif` still did not load;
- waits up to 120 s (was 30 s) for LTE registration, and retries `AT+CGACT=1,1` once after 5 s.

It never loads `ccci_dpmaif` under a running modem (that hung the kernel in #900). `ccci_fsm_scp` fails to
load on this kernel (its FSM is inside `ccci_md_all`); that is expected, not a fault.

**Install (attended, Tom present):** preflight live hash `15585a5e`; back up to
`/var/lib/noobia/backup/cellular-20261205b/`; copy the file only (tmp + py_compile + mv), expect `22fc76cafc044b4cc1aa1dadd6c667656ae0f77b5185bf1985b8dc1c7a5ba8d5`.
Do **not** `rc-service lynx-cellular restart` on the running modem: do a normal reboot, so the service runs
from md1:0. Verify: `grep -E '^(mtk_dvfsrc|ccci_dpmaif) ' /proc/modules` lists both; the log shows an IPv4;
`ping -I ccmni0 -c 4 1.1.1.1` receives replies and `ccmni0` RX is non-zero.

## What this fixes

On 2026-11-27 (#587), Lynx reached `md1:4 READY` and live LTE on `ccmni0`, but `lynx/tools/operator/lynx_cellular_bringup.py` (installed at `/var/lib/noobia/ccci/bringup.py`) only loaded `lynx_amms_fix.ko` and omitted the five staged CCCI kernel modules in `/var/lib/noobia/ccci/modules/` (`ccci_fsm_scp.ko`, `ccci_md_clk.ko`, `ccci_rtc.ko`, `ccci_ccif.ko`, `ccci_dpmaif.ko`), so after reboots `md1` stopped at `2` and `/dev/ttyC0` returned `ENODEV`.

Changes in `lynx/tools/operator/lynx_cellular_bringup.py`:
1. Adds `ensure_ccci_modules()` loading the five staged modules in the exact stock Android `vendor_dlkm.img` (`lib/modules/modules.load` lines 15–20) order:
   `ccci_md_clk` → `ccci_rtc` → `ccci_fsm_scp` → `ccci_ccif` → `ccci_dpmaif`.
2. **Hard pre-insmod safety gate (`check_ccci_insmod_gate`, post-#900/#901 RCU stall fix):** If any of the five CCCI modules is not yet loaded, refuses all CCCI `insmod` unless BOTH `ccci_mdinit`/`ccci_rpcd` are not running AND `/sys/kernel/ccci/boot` is absent or `md1:0`. On refusal, emits a `NOOBIA P3 cellular insmod.refused ...` sense line and exits `0` quietly (no kill, no insmod, no retry).
3. Calls `ensure_ccci_modules()` after `ensure_remoteproc()` and before `ensure_amms_fix()` and `restart_daemons()`.
4. Updates `ensure_amms_fix()` to check `/var/lib/noobia/ccci/modules/lynx_amms_fix.ko` first (with bounded `timeout=15s` and exact `/proc/modules` parsing).
5. Adds a clean disable switch: `/etc/lynx/cellular.disable` (if present, exits `0` quietly).
6. **SIM PIN & APN safety (Gwyn + Aria review fixes):** Removes hardcoded PIN (`0000`) and APN. Reads `SIM_PIN` and `APN` only from private `/etc/lynx/cellular.conf` (`0600 root:root`; refuses group/world-readable files). Redacts BOTH `AT+CPIN=...` and `AT+CGDCONT=...` / `AT+EIAAPN=...` in logs, echoes, and the `pin_failed` latch file. Writes durable latch `/var/lib/noobia/ccci/pin_failed` (`0600`, fsynced) after a single failed unlock.
7. **Downlink RX fix (#905/#906) + `cmdline` hardening (#903):** Sends `AT+EDALLOW=1` (MediaTek single-SIM data allow, never `AT+EDALLOW?`), waits up to 30 s for `AT+CEREG?` LTE registration (`1`/`5`) before `AT+CGATT=1`/`AT+CGACT=1,1`, parses `+EIF: <id>, ifup` -> `ccmni<id % 100>`, sends `AT+EPDN=1,"ifst",1` after bringing `ccmni<N>` UP so MT6983 MD1 enables downlink RX, and checks both `/proc/*/comm` and `/proc/*/cmdline` in `running_ccci_daemons()`.

## Files, Modes, and SHA-256 Hashes

| Repo source | Target on Lynx (port 2222) | Owner & Mode | Baseline SHA-256 (verified 2026-12-04) | New SHA-256 |
|---|---|---|---|---|
| `lynx/tools/operator/lynx_cellular_bringup.py` | `/var/lib/noobia/ccci/bringup.py` | `root:root`, `0700` | `15585a5ee70d628ae57f67900116c89dfe59d58b80580a44e7868a0d16036911` | `22fc76cafc044b4cc1aa1dadd6c667656ae0f77b5185bf1985b8dc1c7a5ba8d5` |

Zero drift: live `/var/lib/noobia/ccci/bringup.py` matches `HEAD^` (`c54613ff...`) byte for byte.

## Preflight (read-only on Lynx port 2222; abort on any mismatch)

```sh
sha256sum /var/lib/noobia/ccci/bringup.py
# Expected: 15585a5ee70d628ae57f67900116c89dfe59d58b80580a44e7868a0d16036911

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
cp -a /var/lib/noobia/ccci/bringup.py /var/lib/noobia/backup/cellular-20261205b/bringup.py
# Copy lynx/tools/operator/lynx_cellular_bringup.py to /var/lib/noobia/ccci/bringup.py.tmp
chown root:root /var/lib/noobia/ccci/bringup.py.tmp
chmod 0700 /var/lib/noobia/ccci/bringup.py.tmp
python3 -m py_compile /var/lib/noobia/ccci/bringup.py.tmp
mv /var/lib/noobia/ccci/bringup.py.tmp /var/lib/noobia/ccci/bringup.py
sha256sum /var/lib/noobia/ccci/bringup.py
# Expected: 22fc76cafc044b4cc1aa1dadd6c667656ae0f77b5185bf1985b8dc1c7a5ba8d5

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
# Expected: Ran 26 tests ... OK
```

## Disable Switch (instant, no reboot)

```sh
touch /etc/lynx/cellular.disable
rc-service lynx-cellular stop
```

## Rollback

```sh
rc-service lynx-cellular stop || true
cp -a /var/lib/noobia/backup/cellular-20261205b/bringup.py /var/lib/noobia/ccci/bringup.py
chown root:root /var/lib/noobia/ccci/bringup.py
chmod 0700 /var/lib/noobia/ccci/bringup.py
sha256sum /var/lib/noobia/ccci/bringup.py
# Expected: 15585a5ee70d628ae57f67900116c89dfe59d58b80580a44e7868a0d16036911

# Post-reboot clean-modem check (REQUIRED before removing cellular.disable):
cat /sys/kernel/ccci/boot
# Expected: md1:0 (or file absent)
pgrep -a 'ccci_mdinit|ccci_rpcd' || echo "no_ccci_daemons:ok"
# Expected: no_ccci_daemons:ok
```
