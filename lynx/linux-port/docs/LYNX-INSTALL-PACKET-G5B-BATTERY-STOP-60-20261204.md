# Lynx install packet — G5b: battery-cell stop 60 C, one supervisor source (2026-12-04)

**Decision:** Tom set the battery-cell stop to **60 C** (was hard-coded 65 C) —
Council #2 item 6, Gwyn note **#817**. This packet implements it:

- `lynx-health-supervisor.sh` reads `BATTERY_STOP_MILLIDEG` from
  `/etc/lynx/guards.conf` (shell-sourced, same pattern as `thermal-watch.sh`
  and `lynx-battery-reserve.sh`), defaulting to `60000`; a missing key or a
  non-number falls back to `60000`, never to the old `65000`.
- `guards.conf` gains `BATTERY_STOP_MILLIDEG=60000` (replacing the existing
  key if present — per #817 it is read by nothing today).
- **One source path:** `/usr/libexec/lynx/quiet-watchers/lynx-health-supervisor.sh`
  is canonical; the legacy `/usr/libexec/lynx-health-supervisor.sh` (which
  `/etc/init.d/lynx-health` prefers today) becomes a **symlink** to it; the
  RAM copy stays last resort. `lynx-quiet-watchers`' `kill_named` now also
  matches a supervisor started from the canonical path, so the guard switch
  can never leave a live watcher behind.
- `lynx-status` (schema 3) reports a `guards` section: conf values, the
  disable-flag state, and the **running supervisor's identity** (pid, script
  path, SHA-256, `reads_guards_conf`), with issues `health_supervisor_stale`
  / `health_supervisor_unidentified` / `health_supervisor_not_running` /
  `battery_stop_millideg_unconfigured` naming exactly what is off.
- The packet restarts the running supervisor from the canonical copy and
  verifies by hash and PID, per #817.

**Not in this packet** (deliberately separate): removing
`/etc/lynx/power-thermal-guard.disable` — its own reviewed, attended,
reversible packet after the clean-history window (Council #2 item 6; G7
self-test stamps the bypass in every history row). Boot-pack regeneration
(follow-up below). The SoC-zone 75000 band / 65000 cooling trigger are a
different sensor and stay as-is (G8 gate 62000 is the worker's, also
different sensor — Gwyn's precision, Council #2).

**Author:** Dushich. **Reviewer:** Gwyn (T5/T7 owner; #817 ask). **Installer:**
Aria. **Principle 10:** no reboot, no poweroff; the supervisor's only action
path remains `lynx-power-mode saving`, gated as before.

## Files (repo blobs at HEAD, SHA-256)

```
9fe6126b4f9e0b13f4849033b0ce58e8ffafd8e7b5c08d262ae7622be038edd2  lynx/linux-port/lynx-health-supervisor.sh          -> /usr/libexec/lynx/quiet-watchers/lynx-health-supervisor.sh
b95a46d340f440931fc75d78fc71c0b94eb6bf3b631adeeb75d42250ec459abc  lynx/linux-port/openrc-lynx-health                 -> /etc/init.d/lynx-health
6c4dbb0489e3383bc403fe033366a2585eae47bfc294052dabd8d6f50892f3ee  lynx/linux-port/quiet-watchers/lynx-quiet-watchers.initd -> /etc/init.d/lynx-quiet-watchers
3999dc81c4e6bc3288044c01d7025fc86966c44f2830591f059060af830e7631  lynx/linux-port/lynx-status.py                     -> /usr/local/bin/lynx-status
+ /etc/lynx/guards.conf edited in place (BATTERY_STOP_MILLIDEG=60000)
```

Repo-side tests (run on Nexus, 2026-12-04): `test_lynx_status` 10/10 OK
(includes new-vs-stale supervisor, unconfigured key, flag reporting);
`bash -n` clean on all three shell files. Focused suites from #815/#807
unaffected.

## Live baseline (Gwyn #817, 2026-12-04 16:05, hash prefixes)

```
35b81920…  /usr/libexec/lynx/quiet-watchers/lynx-health-supervisor.sh   (df14bb8, the G5-G8 install)
8346aca0…  /usr/libexec/lynx-health-supervisor.sh                       (Nov 27; /etc/init.d/lynx-health PREFERS this)
b94c40fd…  /run/lynx/lynx-health-supervisor.sh                          (OLD, mtime 16:48) — this is the one running, pid 31261
/etc/lynx/guards.conf: BATTERY_STOP_MILLIDEG present, read by nothing
/etc/lynx/power-thermal-guard.disable: PRESENT (stays in this packet)
```

## Preflight (read-only; abort on any mismatch and re-baseline)

```sh
python3 lynx/tools/lynx_remote.py run '
  sha256sum /usr/libexec/lynx/quiet-watchers/lynx-health-supervisor.sh \
            /usr/libexec/lynx-health-supervisor.sh \
            /run/lynx/lynx-health-supervisor.sh;
  ls -l /usr/libexec/lynx-health-supervisor.sh;
  cat /run/lynx/health-supervisor/pid;
  tr "\0" " " < /proc/$(cat /run/lynx/health-supervisor/pid)/cmdline; echo;
  cat /etc/lynx/guards.conf;
  stat -c "%a %U:%G" /etc/lynx/guards.conf;
  ls /etc/lynx/power-thermal-guard.disable'
```

Expected: the three baseline hashes above (different = someone touched the
device since 16:05 — stop, re-baseline, re-review), the running PID's
cmdline naming the `/run/lynx/` copy, `BATTERY_STOP_MILLIDEG=` in
guards.conf with whatever value (65000 expected), the disable flag present.

## Install (Aria; every step printed; no reboot/poweroff)

1. **Backup** (everything this packet touches; the two supervisor copies are
   distinct files and would collide in one directory, so they are renamed):
   ```sh
   mkdir -p /var/lib/noobia/backup/g5b-battery60-20261204
   cd /var/lib/noobia/backup/g5b-battery60-20261204
   cp -a /usr/libexec/lynx/quiet-watchers/lynx-health-supervisor.sh ./canonical-lynx-health-supervisor.sh
   cp -a /usr/libexec/lynx-health-supervisor.sh ./legacy-lynx-health-supervisor.sh
   cp -a /etc/init.d/lynx-health ./lynx-health
   cp -a /etc/init.d/lynx-quiet-watchers ./lynx-quiet-watchers
   cd /
   cp -a /usr/local/bin/lynx-status /var/lib/noobia/backup/g5b-battery60-20261204/lynx-status
   cp -a /etc/lynx/guards.conf /var/lib/noobia/backup/g5b-battery60-20261204/guards.conf
   ```
2. **Canonical supervisor:** copy `lynx/linux-port/lynx-health-supervisor.sh`
   to `/usr/libexec/lynx/quiet-watchers/lynx-health-supervisor.sh`;
   `chown root:root; chmod 755`; `busybox sh -n` must pass;
   `sha256sum` must equal `9fe6126b…` (step-1 blob).
3. **One source path:** `ln -sf /usr/libexec/lynx/quiet-watchers/lynx-health-supervisor.sh \
   /usr/libexec/lynx-health-supervisor.sh` (the old real file is backed up in
   step 1). Verify: `ls -l` shows the symlink;
   `sha256sum /usr/libexec/lynx-health-supervisor.sh` == `9fe6126b…`
   (hash follows the symlink to the canonical file).
4. **OpenRC scripts:** copy `openrc-lynx-health` → `/etc/init.d/lynx-health`
   and `quiet-watchers/lynx-quiet-watchers.initd` →
   `/etc/init.d/lynx-quiet-watchers`; `chown root:root; chmod 755`;
   `busybox sh -n` each (OpenRC scripts are shell); hashes `b95a46d3…`,
   `6c4dbb04…`.
5. **lynx-status:** copy `lynx-status.py` → `/usr/local/bin/lynx-status`;
   `chown root:root; chmod 755`; `python3 -m py_compile` must pass;
   hash `3999dc81…`.
6. **guards.conf (atomic, value-only delta):**
   ```sh
   python3 - <<'PY'
   import os, re, stat
   p = '/etc/lynx/guards.conf'
   t = open(p).read()
   line = 'BATTERY_STOP_MILLIDEG=60000'
   if re.search(r'(?m)^[ \t]*BATTERY_STOP_MILLIDEG[ \t]*=', t):
       t = re.sub(r'(?m)^[ \t]*BATTERY_STOP_MILLIDEG[ \t]*=.*$', line, t)
   else:
       if t and not t.endswith('\n'): t += '\n'
       t += line + '\n'
   header = '# BATTERY_STOP_MILLIDEG: Tom 2026-12-04, battery-cell stop 60 C (Council #2 item 6, G5b)\n'
   if header.strip() not in t:
       t = t.replace(line, header + line, 1)
   mode = stat.S_IMODE(os.stat(p).st_mode)
   tmp = p + '.tmp'
   f = open(tmp, 'w'); f.write(t); f.flush(); os.fsync(f.fileno()); f.close()
   os.chmod(tmp, mode); os.replace(tmp, p)
   print(open(p).read())
   PY
   ```
   Printed result must show every pre-existing key unchanged,
   `BATTERY_STOP_MILLIDEG=60000`, and the header comment. `stat -c %a`
   must match the preflight mode (preserved by construction).
7. **Restart the supervisor from the canonical copy** (the `stop()` in
   `lynx-health` is a deliberate no-op since #785 — never `rc-service
   restart`; explicit kill, clear sticky state, start):
   ```sh
   old=$(cat /run/lynx/health-supervisor/pid 2>/dev/null || true)
   if [ -n "$old" ]; then kill "$old"
     for i in 1 2 3 4 5 6 7 8 9 10; do kill -0 "$old" 2>/dev/null || break; sleep 1; done
   fi
   rm -rf /run/lynx/health-supervisor
   nohup /bin/sh /usr/libexec/lynx/quiet-watchers/lynx-health-supervisor.sh --watch \
     > /run/lynx/health-supervisor.log 2>&1 < /dev/null &
   sleep 2
   ```
8. **Quiet-watchers service note:** do not start/restart
   `lynx-quiet-watchers` in this step. With the disable flag present its
   start path would stop the RAM watchers — a state change outside this
   packet's scope. Its new `kill_named` covers the canonical path too, so
   the next legitimate start (flag-removal packet) is safe.

## Verify

- `sha256sum` of the four installed files == packet hashes (supervisor both
  via canonical and via the symlink); `ls -l /usr/libexec/lynx-health-supervisor.sh`
  shows the symlink.
- New PID alive and **canonical**:
  `pid=$(cat /run/lynx/health-supervisor/pid); kill -0 $pid && tr '\0' ' ' < /proc/$pid/cmdline`
  → names `/usr/libexec/lynx/quiet-watchers/lynx-health-supervisor.sh`.
- `sh /usr/libexec/lynx/quiet-watchers/lynx-health-supervisor.sh --once` →
  `LYNX_HEALTH_OK … battery_stop_millidegrees=60000 …` (if it reports
  prerequisite failures instead, they must be the same pre-existing ones as
  before the swap — record them, do not chase them here).
- `python3 /usr/local/bin/lynx-status | python3 -c \
   'import json,sys; g=json.load(sys.stdin)["guards"]; \
    print(g["battery_stop_millideg"], g["guard_disable_flag"], g["supervisor"]["reads_guards_conf"])'`
  → `60000 True True`; and `issues` must NOT contain
  `health_supervisor_stale` or `battery_stop_millideg_unconfigured`.
- `cat /etc/lynx/guards.conf` shows `BATTERY_STOP_MILLIDEG=60000` + header;
  `stat -c %a` unchanged from preflight.
- No new `LYNX_HEALTH_FAILURE` / `LYNX_HEALTH_LOW_POWER_QUIESCENT` lines in
  `/run/lynx/health-supervisor/events.log` beyond the pre-swap baseline
  (the new code path must not have fired at rest), and
  `cat /var/lib/noobia/power-mode` unchanged.

## Disable (switch back the new behaviour)

- Threshold: set `BATTERY_STOP_MILLIDEG=65000` in `/etc/lynx/guards.conf`
  (the new supervisor honours the conf — no binary swap needed).
- Full: the rollback below.

## Rollback

```sh
cd /var/lib/noobia/backup/g5b-battery60-20261204
cp -a ./canonical-lynx-health-supervisor.sh /usr/libexec/lynx/quiet-watchers/lynx-health-supervisor.sh
rm -f /usr/libexec/lynx-health-supervisor.sh
cp -a ./legacy-lynx-health-supervisor.sh /usr/libexec/lynx-health-supervisor.sh
cp -a ./lynx-health /etc/init.d/lynx-health
cp -a ./lynx-quiet-watchers /etc/init.d/lynx-quiet-watchers
cp -a ./lynx-status /usr/local/bin/lynx-status
cp -a ./guards.conf /etc/lynx/guards.conf
```
then the same explicit kill/state-clear/start as step 7, but launching the
**restored canonical** copy, and re-verify `--once` shows the old 65000
behaviour.

## Attendance

- Author: Dushich (packet + repo commits).
- Review: Gwyn (T5/T7, #817 ask) — one review per change.
- Install: Aria.
- Lynx: no consent needed for the guard value (Tom's decision); the
  supervisor keeps quiescing, never powering off (Principle 10).

## Follow-ups (not blockers)

1. **Boot pack:** `autonomous-health-start.sh` still copies
   `$PACK/scripts/lynx-health-supervisor.sh` to `/run/lynx/` at early boot,
   so after a reboot the boot-pack's copy runs until regenerated. Regenerate
   the boot pack from the repo supervisor (separate task, G5-G8 territory);
   until then, after any reboot, re-run step 7.
2. **Guard-disable flag removal:** separate attended packet after the
   clean-temperature history (item 6; G7 self-test warn `0803a74` stamps the
   bypass in each history row, so the window is visible).
3. `lynx-status` schema is now **3**; the only consumer is the worker's
   ready gate (`noob-agent.json`), which skips while the disable flag is
   present, and gains nothing but the new `guards` section otherwise.
