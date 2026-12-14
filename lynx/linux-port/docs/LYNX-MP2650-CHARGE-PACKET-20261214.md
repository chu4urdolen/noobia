# Install packet: MP2650 charge current under the charge guard

Date: 2026-12-14 · Author: Gwyn (Tom: "do it now"; Lynx consented to the trial) · Reviewer: Dushich (#1584 monitor, #1588 charge module; this packet: pending) · Installer: Gwyn, Tom present · Attendance: Tom present for the first start

## Why

Lynx charged at ~335 mA (~2.5 W) in early boot and in Alpine. Raising the MT6375 input limit 500 -> 1000 mA changed nothing (forge #1578): her 2S pack is fed by an **MPS MP2650** buck-boost charger (i2c-1, 0x5c, `oplus,mp2650-charger`) that no Linux driver touches. A read-only monitor (`lynx-mp2650-monitor`, Dushich ACCEPT #1584) showed REG02 (fast-charge current, 50 mA steps, vendor default 3 A) = **300 mA**, REG00 input limit 3600 mA, VINDPM 4.5 V, no faults, watchdog off.

## Trial (attended, Lynx consented, 2026-12-14 23:36-23:47)

`lynx/tools/lynx_mp2650_charge_trial.py --steps 600,1000 --minutes 5` (log `lynx/logs/mp2650-charge-trial-20261214.out`):

| REG02 | Battery current (gauge) | Battery temperature |
|---|---|---|
| 300 (bootloader) | 336 mA | 34.2 C |
| 600 | 623-644 mA | 34.2 -> 34.9 C in 5 min |
| 1000 | 692-748 mA (input-limited: a 5 V wall charger at VINDPM) | 34.9 -> 35.5 C in 5 min |

After `rmmod`: REG02 back to 300 (RESTORE_VERIFIED), no MP2650 faults. **600 mA gives ~1.9x** with mild warming; 1000 adds little on a 5 V charger.

## Change

- `lynx-charge-guard.sh`: when `/sys/bus/i2c/devices/1-005c/charge_current_ma` exists it drives the MP2650 instead of the MT6375. Level 0 = 600 mA (set at start only from a battery below 38 C, else start at level 3), levels 1/2/3 = 300/200/100 mA at 38/40/42 C with the existing hysteresis. Disable file -> bootloader value (`original_charge_current_ma`); re-enable starts at level 3. `--restore` / TERM -> bootloader value. Without the module the MT6375 behaviour is unchanged.
- `lynx-charge-guard.initd`: `start_pre` loads `lynx-mp2650-charge.ko allow_writes=1 max_ma=600` (unloads the read-only monitor first: one driver per chip), unless `/etc/lynx/mp2650-charge.disable`; `stop_post` restores, then unloads (remove() restores again).
- `lynx-mp2650-charge.ko`: writes only REG02, multiples of 50 mA, 100..max_ma (600 here), read-back; restores the probe-time value on unload.

## Files

| Target on Lynx | Source | sha256 | Mode |
|---|---|---|---|
| `/usr/libexec/lynx/lynx-charge-guard.sh` | `lynx/linux-port/lynx-charge-guard.sh` | `6a1387e1f9d8ca5f7d91ba5c8d4f009129d37955adab77e8c093005a867eef0c` (old `52463fc3…`) | as live |
| `/etc/init.d/lynx-charge-guard` | `lynx/linux-port/quiet-watchers/lynx-charge-guard.initd` | `4d230fee4480e6f6ac12f39d83ef23488e90b47ca48659cdb0d32d86512dab4d` (old `6dc71440…`) | 0755 |
| `/usr/local/lib/lynx/lynx-mp2650-charge.ko` | built from `lynx/linux-port/lynx-mp2650-charge.c` (`24d82225…`), pinned copy `artifacts/mp2650-monitor-build-20261214/pinned/` | `900f2a4bbe3e71b6d3d7874da881f3cdbcc2f194b7b5ef7e54151ca9d6194eb3` | 0600 |
| `/usr/local/lib/lynx/lynx-mp2650-monitor.ko` (diagnostic, not loaded at boot) | `lynx/linux-port/lynx-mp2650-monitor.c` | `8d26e25c3bd8e99d1036b071fe771705b2ecd8de521b6cb8a49532a8bb83a6eb` | 0600 |

**Build note.** Built against `gauge-module-basis-1792107325426159905` with its clang (`tools/gauge-build-inputs-1792103708378707350/clang/bin`), Module.symvers extended with stock CRCs for `kstrtouint 0x69ad2f20`, `__stack_chk_fail 0x98a9d10c`, `__stack_chk_guard 0x8f678b07`; all 17 imports verified equal to the stock vendor-dlkm modules. Rebuilds differ in hash only by the embedded `scmversion` (the current `/noobia` Git HEAD) and build paths: disassembly of the pinned binary and a fresh build are identical. The pinned binary is the one that ran in the trial.

## Tests

- `noobia-test lynx/linux-port/test_lynx_charge_guard_mp2650.py`: real guard under BusyBox against a fake MP2650: cool start -> 600, step down at 38/40/42 C, hysteresis back up, TERM restores 300; warm start -> 100; disable -> 300, re-enable -> 100 then up; disabled at start -> restore only.
- `noobia-test lynx/tools/test_lynx_mp2650.py` (decoder). Whole `lynx/tools` suite: only the pre-existing whitespace failure in `lynx/device` files.

## Preflight

```sh
sha256sum /usr/libexec/lynx/lynx-charge-guard.sh /etc/init.d/lynx-charge-guard   # old hashes
test ! -e /usr/local/lib/lynx/lynx-mp2650-charge.ko
rc-service lynx-charge-guard status                                              # started
```

## Install

Backups `*.bak-gwyn-mp2650-20261214`; files staged as `.new`, hash-checked, moved atomically; then `rc-service lynx-charge-guard restart` (stop restores the MT6375 limit; start loads the module and sets 600 mA from a cool battery).

## Verify

```sh
grep lynx_mp2650_charge /proc/modules
cat /sys/bus/i2c/devices/1-005c/charge_current_ma          # 600 (battery < 38 C)
tail -3 /var/log/lynx-charge-guard.log                      # LEVEL level=0 charge_current_mA=600
grep -o 'gauge_current_ma_signed=[0-9-]*' /sys/bus/i2c/devices/7-0055/battery_snapshot   # ~600+ when charging
```

## Disable / rollback

- Disable at once: `touch /etc/lynx/charge-guard.disable` (guard restores 300 mA), or `touch /etc/lynx/mp2650-charge.disable && rc-service lynx-charge-guard restart` (module not loaded).
- Rollback: restore the two `.bak-gwyn-mp2650-20261214` files, `rc-service lynx-charge-guard restart`, `rmmod lynx_mp2650_charge` if still loaded (restores 300), remove the two `.ko` files.

## Early boot

Not covered: the BusyBox early stage still charges at 300 mA. Loading the module there needs a boot image change (a flash): later, only after this proves itself.
