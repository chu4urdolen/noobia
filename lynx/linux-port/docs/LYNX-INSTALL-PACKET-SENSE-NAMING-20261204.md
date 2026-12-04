# Lynx install packet — security senses name known neighbours (2026-12-04)

**Decision:** Council #2 item 8 — Lynx's security senses should say *who* is
knocking, not only the address: 192.168.100.106 becomes **Nexus** in S10
(`lynx_sense_security.py`) and S11 (`lynx_sense_guard.py`) events, while every
event still carries its `peer`/`source_ip` field (Gwyn's review #823:
patterns match on sense/event/fields, not text, so nothing breaks).
Commit **28898bc** (Dushich), reviewed by Gwyn (**#823 APPROVE**, whose
install note this packet follows: *the lib must ship TOGETHER with both
senses* — both import `host_name`; one installed alone dies with
ImportError).

**Author:** Dushich. **Reviewer:** Gwyn (code #823; packet review requested
2026-12-04). **Installer:** Aria.
**Principle 10:** no reboot, no poweroff; only a userland service restart,
and the initd's existing respawn limit (3 per 600 s) applies.

## Files (repo blobs at HEAD 5236366, SHA-256)

```
9e037473f53ee4d396cdb9a79cc9fb2fa35cdc3edd66deb5131c5fd08b6004dc  lynx/senses/common/lynx_senses_lib.py          -> /usr/local/lib/noobia/senses/common/lynx_senses_lib.py      (600 root:root)
53a7bab52dcff3047d40f80cad284b911b93f52f466c3c969d54bc4b89df4dce  lynx/senses/security/lynx_sense_security.py -> /usr/local/lib/noobia/senses/security/lynx_sense_security.py (755 root:root)
1fc218c16336e3cf6d77e185451e6a6f4f52d1083d1b03d0bef247da461ca623  lynx/senses/security/lynx_sense_guard.py    -> /usr/local/lib/noobia/senses/security/lynx_sense_guard.py    (755 root:root)
```

Additive change: `lynx_senses_lib.py` gains `KNOWN_HOST_NAMES` +
`host_name()`; the two senses call it for display text only — fields,
patterns, thresholds and all other behaviour are untouched.

Repo-side tests (Nexus, 2026-12-04, all OK): `test_gwyn_senses` 25/25
(`lynx/senses`), `test_lynx_sense_security` 6/6 (`lynx/senses/security`),
`test_senses` + `test_extended_senses` 55/55.

## Live baseline (verified 2026-12-04 18:3x, Lynx back on LAN)

```
4f9d2e23…  /usr/local/lib/noobia/senses/common/lynx_senses_lib.py          600 root:root
7108bff0…  /usr/local/lib/noobia/senses/security/lynx_sense_security.py    755 root:root
66087865…  /usr/local/lib/noobia/senses/security/lynx_sense_guard.py       755 root:root
```

All three live hashes equal the repo blobs at **e738e66** — i.e. live is
exactly the state immediately before 28898bc, with **no drift**, so the
only delta this packet installs is the naming change. `lynx-senses` loop
running under supervise-daemon (pid 30736 at baseline; record the current
one).

## Preflight (read-only; abort on any mismatch and re-baseline)

```sh
python3 lynx/tools/lynx_remote.py run '
  sha256sum /usr/local/lib/noobia/senses/common/lynx_senses_lib.py \
            /usr/local/lib/noobia/senses/security/lynx_sense_security.py \
            /usr/local/lib/noobia/senses/security/lynx_sense_guard.py;
  stat -c "%a %U:%G %n" /usr/local/lib/noobia/senses/common/lynx_senses_lib.py \
            /usr/local/lib/noobia/senses/security/lynx_sense_security.py \
            /usr/local/lib/noobia/senses/security/lynx_sense_guard.py;
  grep -c host_name /usr/local/lib/noobia/senses/common/lynx_senses_lib.py \
            /usr/local/lib/noobia/senses/security/lynx_sense_security.py \
            /usr/local/lib/noobia/senses/security/lynx_sense_guard.py;
  pgrep -af lynx_senses_loop;
  tail -5 /var/log/lynx-senses.log'
```

Expected: the three baseline hashes above; modes 600/755/755 root:root;
`host_name` count **0 0 0** (not yet applied); loop + supervise-daemon
alive; no ImportError/crash lines in the log tail.

## Install (Aria; every step printed; no reboot/poweroff)

1. **Backup** (all three; distinct names, one directory):
   ```sh
   mkdir -p /var/lib/noobia/backup/sense-naming-20261204
   cp -a /usr/local/lib/noobia/senses/common/lynx_senses_lib.py            /var/lib/noobia/backup/sense-naming-20261204/
   cp -a /usr/local/lib/noobia/senses/security/lynx_sense_security.py      /var/lib/noobia/backup/sense-naming-20261204/
   cp -a /usr/local/lib/noobia/senses/security/lynx_sense_guard.py         /var/lib/noobia/backup/sense-naming-20261204/
   ls -l /var/lib/noobia/backup/sense-naming-20261204
   ```
2. **Install all three BEFORE any restart** (per #823 they are one unit):
   copy the three repo files to their live paths; `chown root:root`;
   `chmod 600` the lib, `chmod 755` both senses (live modes preserved).
   `sha256sum` each installed file == packet hash above.
   `python3 -m py_compile` all three — must pass.
3. **Import probe (before restart):**
   ```sh
   python3 - <<'PY'
   import importlib.util
   def load(name, path):
       spec = importlib.util.spec_from_file_location(name, path)
       m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m); return m
   lib = load("lynx_senses_lib", "/usr/local/lib/noobia/senses/common/lynx_senses_lib.py")
   assert lib.host_name("192.168.100.106") == "Nexus"
   assert lib.host_name("192.168.100.200") == "192.168.100.200"
   print("host_name probe OK")
   PY
   ```
   → `host_name probe OK`. (This imports the new lib alone — safe, it is
   additive; the senses are not loaded here.)
4. **Restart the senses loop** so the new modules are loaded (senses are
   imported once at loop start, `load_senses()`):
   ```sh
   old=$(pgrep -f lynx_senses_loop.py | head -1); echo old=$old
   rc-service lynx-senses stop
   for i in 1 2 3 4 5 6; do pgrep -f lynx_senses_loop.py >/dev/null || break; sleep 1; done
   pgrep -f lynx_senses_loop.py && { echo OLD LOOP STILL ALIVE; exit 1; }
   rc-service lynx-senses start
   sleep 3
   new=$(pgrep -f lynx_senses_loop.py | head -1); echo new=$new
   [ -n "$new" ] && [ "$new" != "$old" ] && kill -0 "$new" && echo LOOP RESTARTED
   ```
   (If `rc-service stop` does not take — sticky-stop lesson #785 — kill the
   recorded loop PID explicitly, wait for it to exit, confirm with pgrep,
   then start; supervise-daemon respawns at most 3 times per 600 s and
   stops there: it cannot become a reboot or power loop.)

## Verify

- `sha256sum` of all three installed files == packet hashes; `stat -c %a`
  600/755/755 root:root unchanged.
- New loop PID alive, old PID gone (`kill -0`), cmdline names
  `/usr/local/lib/noobia/senses/common/lynx_senses_loop.py`.
- `tail -30 /var/log/lynx-senses.log`: no `ImportError`, no
  `optional sense … :` lines, no crash/respawn storm after the restart.
- Cycles running: `stat -c %y /var/lib/noobia/senses/security/state.json`
  advances across a ~60 s wait (the security sense writes state each cycle).
- `host_name` now present in all three installed files
  (`grep -c host_name` → nonzero, nonzero, 1 in the lib).
- The named display text appears on the next real security event (an SSH
  probe from Nexus arrives via the boot watcher's 45 s cadence); record it
  in the install note when seen — not required to force one.

## Disable

No runtime switch: the change is additive display text in two senses.
Disabling = the rollback below (restores the exact live baseline).

## Rollback

```sh
cd /var/lib/noobia/backup/sense-naming-20261204
cp -a lynx_senses_lib.py      /usr/local/lib/noobia/senses/common/
cp -a lynx_sense_security.py  /usr/local/lib/noobia/senses/security/
cp -a lynx_sense_guard.py     /usr/local/lib/noobia/senses/security/
chmod 600 /usr/local/lib/noobia/senses/common/lynx_senses_lib.py
chmod 755 /usr/local/lib/noobia/senses/security/lynx_sense_security.py \
          /usr/local/lib/noobia/senses/security/lynx_sense_guard.py
```
then repeat step 4 (restart) and verify the three baseline hashes
(4f9d2e23…/7108bff0…/66087865…) are back and the loop is healthy.

## Attendance

Author Dushich (packet 2026-12-04); code review of record Gwyn (#823);
packet review: requested; install: Aria (Lynx back on LAN since 18:31).
