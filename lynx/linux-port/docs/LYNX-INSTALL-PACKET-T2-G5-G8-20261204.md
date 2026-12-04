# Lynx install packet — T2 gaps G5 / G6 / G8 (Council #1 follow-up)

- **Author**: Dushich (coder, 2026-12-04). **Reviewer (required)**: Gwyn. **Installer (required)**: Aria.
- **Mandate**: Council #1 T2 follow-up, forge note #773 (Gwyn handoff): Banshee paused at 17 % weekly; G5 (guards write `cooling_device*/cur_state=1` directly, making `thermal-cooling-watch.sh` cede for good), G6 (`lynx-battery-reserve.sh` stops `lynx-agent`, the real unit is `lynx-agent-worker`), G8 (`worker.ready.max_thermal_mC` is `50000`, below Lynx's normal idle SoC of ~56.8 °C).
- **Principle 10**: this packet contains **no** `reboot`, `poweroff`, `halt` or `shutdown`. The only new action any guard can take is requesting `lynx-power-mode saving` (quiescence).

## Files (repo source → device target, SHA-256, mode)

| Repo file (source of truth) | SHA-256 | Device target | Mode |
| --- | --- | --- | --- |
| `lynx/linux-port/lynx-battery-reserve.sh` | `1bb40bbce9e447b3e343d1940d7b7f9210a2ac0a9fced6f1ee295f7c256d569b` | `/usr/libexec/lynx-battery-reserve.sh` | 755, root:root |
| `lynx/linux-port/thermal-watch.sh` | `47d57b5c2781fe78fc1d04aff48265f09b73bd6fea3c5663e9086954c5b3fe95` | `/usr/libexec/lynx/quiet-watchers/thermal-watch.sh` (re-copied to `/run/lynx/` by `lynx-quiet-watchers`) | 755, root:root |
| `lynx/linux-port/lynx-health-supervisor.sh` | `35b81920f396e2c16fc116d218de903db1e2a7db27c61c521f9ce9c6cb7e6b36` | `/usr/libexec/lynx/quiet-watchers/lynx-health-supervisor.sh` | 755, root:root |
| `lynx/autonomy/noob-agent.json` | `f08e383513a773a1579b0e1c45fbac833e15491f9ef5f7d6dca2793a0518304e` | **merged** into `/etc/noobia/noob.json` (`agent.worker.ready.max_thermal_mC` only) | unchanged (as found) |

## What changed, per gap

- **G5** — all three guards no longer write `cooling_device*/cur_state=1`. Each now requests power saving through `lynx-power-mode saving <reason>` (the same mechanism `thermal-watch.sh` already used); CPU cooling stays owned by `thermal-cooling-watch.sh`, so it never sees a foreign `cur_state=1` and never cedes. `lynx-battery-reserve.sh` keeps its (pre-existing, device-side) `lynx-power-mode saving` call; `thermal-watch.sh` keeps its; the health supervisor gains the same request in its 10-failure quiesce branch.
- **G6** — `lynx-battery-reserve.sh` stops `lynx-agent-worker` (was `lynx-agent`, which does not exist).
- **G8** — `agent.worker.ready.max_thermal_mC` raised `50000 → 62000` (mC) in the repo source `lynx/autonomy/noob-agent.json`, with an in-file `_max_thermal_mC_note` explaining why (Lynx idle SoC ~56.8 °C = 56778 mC observed 2026-12-04; 62000 stays below the 65000 mC guard ceiling). The live `/etc/noobia/noob.json` still holds `50000` (line 268), so step 4 of the install updates it.

## Drift disclosure (reviewer: confirm before install)

The Nov 27 device variants are **newer than the repo HEAD** for all three scripts (repo commits predate them: `aa4c04b`, `7689bd7`, `bdde0ae`, 2026-11-22/23; device mtimes 2026-11-27). Device-side calibrations **absent from the repo** that are **preserved** in the files of this packet:

- `thermal-watch.sh`: sources `/etc/lynx/guards.conf`; `STOP_MILLIDEGREES=${THERMAL_STOP_MILLIDEG:-65000}`; `READS_TO_ACT=${READS_TO_ACT:-10}` (repo had hard-coded `75000`).
- `lynx-health-supervisor.sh`: hot bands `battery < 65000`, zone `< 75000`, cooling-required-at `≥ 65000` (repo had `45000 / 60000 / 45000`); its old header claiming "requests power-off after three consecutive" was replaced by an accurate one (the code never powers off — verified by diff, the failure branch was otherwise identical to repo).
- `lynx-battery-reserve.sh`: `CUTOFF=5`, `CRITICAL_CUTOFF=5` (repo had `20/10`), sources `/etc/lynx/guards.conf`, and already carried the `lynx-power-mode saving` call.

Committing these converges the repo with the device; the installer must still verify against live hashes (below).

## Live baseline (read-only, 2026-12-04, via `python3 lynx/tools/lynx_remote.py run ...`)

```
a8fa32ab1e03073153651e8cf2a1bcfb2f90b0011941c41cbcbcb70eb6f900a8  /usr/libexec/lynx-battery-reserve.sh
9a7490d813a45559523fa575efaa3348f8d832bff1f333b4db2f631f86b52571  /usr/libexec/lynx/quiet-watchers/thermal-watch.sh
b94c40fd807fbc09d87d01555dcda8c70361092f7f78910a54fc7a110a895e75  /usr/libexec/lynx/quiet-watchers/lynx-health-supervisor.sh
/etc/noobia/noob.json:268:        "max_thermal_mC": 50000,
/etc/lynx/power-thermal-guard.disable: PRESENT
/var/lib/noobia/power-mode: active
```

## Preflight (read-only; abort on any mismatch)

```sh
python3 lynx/tools/lynx_remote.py run \
 'sha256sum /usr/libexec/lynx-battery-reserve.sh \
   /usr/libexec/lynx/quiet-watchers/thermal-watch.sh \
   /usr/libexec/lynx/quiet-watchers/lynx-health-supervisor.sh; \
  sed -n "s/.*\"max_thermal_mC\": \([0-9]*\),.*/max_thermal_mC=\1/p" /etc/noobia/noob.json | head -1; \
  cat /var/lib/noobia/power-mode'
```
Expected: the three baseline hashes above (if they differ, someone changed the device since 2026-12-04 — stop and re-baseline), `max_thermal_mC=50000`, `active`.

## Install (Aria; every step printed; no reboot/poweroff)

1. Backup: `mkdir -p /var/lib/noobia/backup/t2-g5g6g8-20261204 && cp -a /usr/libexec/lynx-battery-reserve.sh /usr/libexec/lynx/quiet-watchers/thermal-watch.sh /usr/libexec/lynx/quiet-watchers/lynx-health-supervisor.sh /etc/noobia/noob.json /var/lib/noobia/backup/t2-g5g6g8-20261204/`
2. Copy the three repo files to their targets; `chown root:root; chmod 755`; `busybox sh -n` each (must pass).
3. Sanity on device: `grep -c 'echo 1 > .*/cur_state' <targets>` → `0` per file; `grep -n 'rc-service lynx-agent-worker stop' /usr/libexec/lynx-battery-reserve.sh` → 1 hit.
4. G8 merge (only if step-1 value is 50000):
   `python3 -c 'import json,os,stat; p="/etc/noobia/noob.json"; d=json.load(open(p)); r=d["agent"]["worker"]["ready"]; assert r.get("max_thermal_mC")==50000, r; r["max_thermal_mC"]=62000; t=p+".tmp"; f=open(t,"w"); json.dump(d,f,indent=2); f.flush(); os.fsync(f.fileno()); f.close(); os.chmod(t,stat.S_IMODE(os.stat(p).st_mode)); os.replace(t,p)'` — then `python3 -m json.tool /etc/noobia/noob.json >/dev/null` (must pass) and `stat -c '%a' /etc/noobia/noob.json` must report `600` (mode preserved by construction, not just asserted).
5. Services: the reserve guard is sticky — `stop()` is a deliberate no-op (it warns and returns 0) and `start()` is idempotent (it returns 0 while a live PID exists), so a plain `rc-service lynx-battery-reserve restart` leaves the running (old, pre-T2) guard alive. Replace it explicitly: `[ -r /run/lynx/battery-reserve/pid ] && kill "$(cat /run/lynx/battery-reserve/pid)"`, then `rm -rf /run/lynx/battery-reserve` (clear the sticky state; the guard has no trap-based cleanup), then `rc-service lynx-battery-reserve start` (this now runs the new T2 script). For the quiet watchers: if `/etc/lynx/power-thermal-guard.disable` is present the `lynx-quiet-watchers` start path stops the RAM watchers (nothing running to update; the storage copies are already new); if absent, `rc-service lynx-quiet-watchers restart` (re-copies `SRC` to `/run/lynx/`).
6. Worker pickup of the new `max_thermal_mC`: if no agent job is running, `rc-service lynx-agent-worker restart` once (LNX-H4b pattern); otherwise note it and let the next worker start pick it up.

## Verify

- `sha256sum` of the three installed scripts == packet hashes (step-2 values).
- `python3 -c 'import json;print(json.load(open("/etc/noobia/noob.json"))["agent"]["worker"]["ready"]["max_thermal_mC"])'` → `62000`.
- `rc-status lynx-battery-reserve lynx-quiet-watchers lynx-agent-worker` → started (or, with the guard switch present, the quiet-watchers stop-path is the expected state).
- `cat /var/lib/noobia/power-mode` → unchanged (`active`); no new `LYNX_HEALTH_FAILURE`/`LYNX_BATTERY_RESERVE_LOW_POWER` lines in `/run/lynx/health-supervisor/events.log` and `logread` since install (the new code path must not have fired at rest).

## Disable (switch back the new behaviour)

The guard switch `/etc/lynx/power-thermal-guard.disable` already gates `thermal-watch.sh`/`lynx-health-supervisor.sh` (and, per `lynx-quiet-watchers`, stops them while present). `lynx-battery-reserve.sh` never consulted the switch, before or after — its action path is now only `lynx-power-mode saving` + stopping two services; to neutralise a misbehaving reserve guard, note `rc-service lynx-battery-reserve stop` is a **deliberate no-op** (sticky safety by design; it just warns). Actually stop the running watcher: `[ -r /run/lynx/battery-reserve/pid ] && kill "$(cat /run/lynx/battery-reserve/pid)"`, then `rm -rf /run/lynx/battery-reserve` to clear the sticky state so a later start is clean. No config file to remove.

## Rollback

```sh
cd /var/lib/noobia/backup/t2-g5g6g8-20261204
cp -a lynx-battery-reserve.sh /usr/libexec/lynx-battery-reserve.sh
cp -a thermal-watch.sh /usr/libexec/lynx/quiet-watchers/thermal-watch.sh
cp -a lynx-health-supervisor.sh /usr/libexec/lynx/quiet-watchers/lynx-health-supervisor.sh
cp -a noob.json /etc/noobia/noob.json
chown root:root /usr/libexec/lynx-battery-reserve.sh /usr/libexec/lynx/quiet-watchers/*.sh
chmod 755 /usr/libexec/lynx-battery-reserve.sh /usr/libexec/lynx/quiet-watchers/thermal-watch.sh /usr/libexec/lynx/quiet-watchers/lynx-health-supervisor.sh
# the reserve guard is sticky: stop() is a deliberate no-op and start() is idempotent,
# so a plain restart would leave the running (new) guard alive. Replace it explicitly:
[ -r /run/lynx/battery-reserve/pid ] && kill "$(cat /run/lynx/battery-reserve/pid)"
rm -rf /run/lynx/battery-reserve   # clear sticky state so the next start is clean
rc-service lynx-battery-reserve start   # now runs the restored (old) script
rc-service lynx-quiet-watchers restart   # re-copies SRC to /run/lynx when the guard switch is absent
# once, with no agent job running: rc-service lynx-agent-worker restart
```
Expected: pre-baseline hashes restored; `max_thermal_mC` back to `50000`; power-mode unchanged.

## Optional follow-up (NOT in this packet; needs explicit decision)

Removing `/etc/lynx/power-thermal-guard.disable` re-enables the worker `ready()` heat gate **and** starts the RAM watchers under the new `62000` mC ceiling. G8's calibration makes that safe *if* the idle-SoC observation holds; do it in its own reviewed packet after at least one day of clean `62000` readings.

## Evidence collected by the author (Nexus, 2026-12-04)

- `bash -n`, `dash -n`, `busybox sh -n`: clean on all three scripts.
- Functional test in a busybox-ash chroot with `lynx-power-mode`/`rc-service` stubs (13/13 PASS): each guard requests `lynx-power-mode saving <reason>`, stops `lynx-agent-worker` + `lynx-senses` (and still stops them if `lynx-power-mode` is missing), `thermal-watch` is a no-op when already saving, supervisor logs `LYNX_HEALTH_LOW_POWER_QUIESCENT` and requests saving; **no `cur_state` write, no stop of the nonexistent `lynx-agent` unit**.
- Repo grep: zero direct `cur_state` writes, zero `reboot|poweroff|halt|shutdown`, one `rc-service lynx-agent-worker stop` in the reserve guard, one `lynx-power-mode saving` per guard.
- `lynx/autonomy/noob-agent.json`: valid JSON; `max_thermal_mC = 62000`; the `_max_thermal_mC_note` key is ignored by `common/autonomy/agent/worker.py` (it reads named keys only, `r.get(...)`) and is stripped by `install_h4b.py`'s merge filter (`if not k.startswith("_")`).

## Attendance

Author Dushich (no self-review); reviewer of record **Gwyn**; installer **Aria**.

## Installed 2026-12-04 by Aria (forge-db #785): deviation from step 5

`lynx-battery-reserve`'s OpenRC `stop()` deliberately does nothing, so
`rc-service lynx-battery-reserve restart` leaves the old watcher process
running the old script. Aria stopped the verified old PID, ran `rc-service
lynx-battery-reserve zap`, started it again, and checked the new PID. Use the
same steps for any init script whose `stop()` is a no-op. Check `stop()` before
trusting `restart`.
