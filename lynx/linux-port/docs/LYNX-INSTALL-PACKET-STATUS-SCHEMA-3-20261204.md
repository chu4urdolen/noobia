# Lynx install packet — senses accept lynx-status schema >= 2 (2026-12-04)

**Regression:** G5b (installed #826) raised `lynx-status` from schema 2 to
schema 3 — purely additive (the `guards` section; only the version line
itself changed). But `lynx_senses_lib.py:lynx_status()` pinned
`schema == 2`, so since that install the **power (S4) and wifi (S3) senses
fail every cycle** with `LookupError: lynx-status schema is 3, expected 2`
(Aria found it in preflight; Gwyn analysis **#830**; my review #824 missed
it — consumer pin not checked). The T4 self-test now catches it:
`7735f64` fails `senses` on any logged sense failure
(EXPECTED_DOWN aside — bluetooth, LNX-18).

**Fix (Gwyn's shape, #830):** accept `schema >= 2`; keep `LookupError`
for a non-dict or a schema below 2 (a downgrade stays a hard fail). Two
tests added: schema 3 accepted, non-dict rejected.

**Author:** Dushich. **Reviewer:** Gwyn (code + packet; #830 shape).
**Installer:** Aria. **Principle 10:** no reboot, no poweroff; one
userland service restart under the existing respawn cap.

## Files (repo blob at HEAD, SHA-256)

```
58aceebe525e7519e79b4ea0ba0838df2e22cee09d813d8fca467806fe3a7509  lynx/senses/common/lynx_senses_lib.py  -> /usr/local/lib/noobia/senses/common/lynx_senses_lib.py  (600 root:root)
```

Only the lib changes. The two senses, `lynx-status` itself, and everything
else stay exactly as installed (#831, #826).

Repo-side tests (Nexus, 2026-12-04, all OK): `test_senses` +
`test_gwyn_senses` + `test_extended_senses` 82/82 (incl. the two new
schema tests); `test_lynx_selftest` 13/13 (Gwyn's 7735f64, the coverage
that caught this).

## Live baseline (verified 2026-12-04 18:5x, post #831)

```
9e037473f53ee4d396cdb9a79cc9fb2fa35cdc3edd66deb5131c5fd08b6004dc  /usr/local/lib/noobia/senses/common/lynx_senses_lib.py   600 root:root
/var/log/lynx-senses.log: recurring 'sense power: … "lynx-status schema is 3, expected 2"' and same for wifi
                           (plus expected-down 'sense bluetooth: bluetoothd not answering')
```

## Preflight (read-only; abort on mismatch and re-baseline)

```sh
python3 lynx/tools/lynx_remote.py run '
  sha256sum /usr/local/lib/noobia/senses/common/lynx_senses_lib.py;
  stat -c "%a %U:%G" /usr/local/lib/noobia/senses/common/lynx_senses_lib.py;
  pgrep -af lynx_senses_loop.py | head -2;
  n=$(tail -40 /var/log/lynx-senses.log | grep -c "schema is 3"); echo "baseline schema-3 errors in tail40: $n"'
```

Expected: hash `9e037473…`, mode 600 root:root, loop alive, and
`n >= 1` (the regression still firing — the baseline the fix must stop).

## Install (Aria; every step printed; no reboot/poweroff)

1. **Backup:**
   ```sh
   mkdir -p /var/lib/noobia/backup/status-schema3-20261204
   cp -a /usr/local/lib/noobia/senses/common/lynx_senses_lib.py /var/lib/noobia/backup/status-schema3-20261204/
   ```
2. **Install:** copy the repo `lynx/senses/common/lynx_senses_lib.py` to
   `/usr/local/lib/noobia/senses/common/lynx_senses_lib.py`;
   `chown root:root; chmod 600`; `sha256sum` == `58aceebe…`;
   `python3 -m py_compile` must pass.
3. **Import probe (before restart):**
   ```sh
   python3 - <<'PY'
   import importlib.util, json
   spec = importlib.util.spec_from_file_location("lynx_senses_lib",
       "/usr/local/lib/noobia/senses/common/lynx_senses_lib.py")
   lib = importlib.util.module_from_spec(spec); spec.loader.exec_module(lib)
   assert lib.host_name("192.168.100.106") == "Nexus"        # naming still present
   lib.run_cmd = lambda argv, timeout=8.0: (0, json.dumps({"schema": 3, "battery": {}}))
   assert lib.lynx_status()["schema"] == 3                   # schema 3 accepted
   try:
       lib.run_cmd = lambda argv, timeout=8.0: (0, json.dumps({"schema": 1}))
       lib.lynx_status(); raise SystemExit("schema 1 was accepted")
   except LookupError:
       pass                                                   # < 2 still rejected
   print("schema probe OK")
   PY
   ```
   → `schema probe OK`.
4. **Restart the senses loop** (senses import the lib once at start):
   same as the sense-naming packet — `rc-service lynx-senses stop`,
   confirm the old loop PID is gone (explicit kill fallback per #785),
   `rc-service lynx-senses start`, confirm a new live PID.

## Verify

- Installed hash == `58aceebe…`, mode 600 root:root.
- New loop PID alive, old PID gone; `/var/log/lynx-senses.log` tail after
  the restart: **no new `schema is 3` lines across at least two sense
  cycles** (wait ~60 s; bluetooth `bluetoothd not answering` lines remain —
  EXPECTED_DOWN, LNX-18).
- `python3 lynx/tools/selftest/lynx_selftest.py run` (Nexus): the `senses`
  assertion reports **pass** (or at most its warn-only form when she is
  inactive) with no `failing:` senses in the detail; the previous run's
  `power x…/wifi x…` counts are the last ones ever.

## Disable / Rollback

Disable = rollback (the pin is binary). Restore the backup:
```sh
cp -a /var/lib/noobia/backup/status-schema3-20261204/lynx_senses_lib.py \
      /usr/local/lib/noobia/senses/common/
chmod 600 /usr/local/lib/noobia/senses/common/lynx_senses_lib.py
```
then repeat step 4 (restart). Verify hash back to `9e037473…` and the
loop healthy — with the known consequence that the schema-3 power/wifi
LookupErrors resume (they are pre-existing failures, not new damage).
