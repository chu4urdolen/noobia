# Lynx install packet — camera sense: restore dropped-camera protection (2026-12-04)

**What is wrong:** live Lynx runs the **813d099** camera sense (`4fd8bbc1…`,
"dual-camera everywhere"). That commit hardcoded `plan = ["wide", "front"]`,
so `run()` **ignores `state["dropped"]`**. Consequence (verified by probe):
a camera that keeps failing is **hammered every minute** — `state["dropped"]`
accumulates `["wide","wide","wide","wide"]` and a `P3 … unavailable` line is
spammed every cycle — instead of the sense's own documented promise:
"A camera that keeps failing is dropped for the boot; the others go on."
Banshee's **0cc8ef7** restores the per-camera drop/pause: wide fails 3× →
dropped for the boot, front keeps running; if the last camera then fails 3×
→ the sense pauses (`off`) for the boot. It also re-gates front on
`FRONT_WITH_EVERY_LOOK`. Dushich reviewed the fix and its three aligned tests
(forge note **#837**): they were genuinely stale (they tested behaviour 813d099
removed), now honestly match the code; `test_lynx_sense_camera` 29/29.

**Scope:** deploy the reviewed drop-restoration. This packet ships **only**
`lynx_sense_camera.py`. It does **not** restore the macro close-up (open
decision for Tom — see #837) and does **not** start the camera service (it is
currently not running — a separate item to triage).

**Author:** Dushich (review #837). **Reviewer:** Gwyn (or Banshee).
**Installer:** Aria. **Principle 10:** no reboot, no poweroff; at most one
userland service restart under the existing respawn cap — and only if the
service was already running.

## Files (repo blob at HEAD, SHA-256)

```
c5db943725bb906e5bce2717a4ddcbeff41bcc88ebe0c119f4d4f9c5b0e9d544  lynx/senses/camera/lynx_sense_camera.py  -> /usr/local/lib/noobia/senses/camera/lynx_sense_camera.py  (600 root:root)
```

Dependencies are already current on Lynx (verified 2026-12-04) and are NOT
shipped: `lynx_camera_frame.py` = `6622c0ef…`, and the shared
`lynx_senses_lib.py` (the schema-3 fix from #835) = `58aceebe…`.

Repo-side tests (Nexus, 2026-12-04, all OK): `test_lynx_sense_camera` 29/29 —
incl. `test_a_failing_camera_is_dropped_the_other_goes_on_then_pause` (the
drop/pause path) and the two aligned tests
`test_uses_wide_rear_camera` / `test_caption_only_scene_spoken_on_transition`.
Test count is 29 at both 813d099 and 0cc8ef7 (none deleted, three rewritten).

## Live baseline (verified 2026-12-04)

```
4fd8bbc19aa82e0ecf8b63c48c3e3848b18ebc4dfdf68ab08e28c2211e996a11  /usr/local/lib/noobia/senses/camera/lynx_sense_camera.py   600 root:root   (813d099 baseline)
6622c0ef68117f7bf2026d0b2ddf885ab457da83e8bc48d2436794a039daf8f7  /usr/local/lib/noobia/senses/camera/lynx_camera_frame.py    (current, no change)
58aceebe525e7519e79b4ea0ba0838df2e22cee09d813d8fca467806fe3a7509  /usr/local/lib/noobia/senses/common/lynx_senses_lib.py       (current, no change)
/etc/init.d/lynx-camera-sense present (supervise-daemon, --loop --every 60, respawn_max=3/900s)
lynx-camera-sense: linked into a runlevel, but NOT currently running (no process)
no disable switch present (/etc/lynx/disable-camera-capture, /etc/noobia/camera.disable)
```

## Preflight (read-only; abort on mismatch and re-baseline)

```sh
python3 lynx/tools/lynx_remote.py run '
  sha256sum /usr/local/lib/noobia/senses/camera/lynx_sense_camera.py
             /usr/local/lib/noobia/senses/camera/lynx_camera_frame.py
             /usr/local/lib/noobia/senses/common/lynx_senses_lib.py;
  stat -c "%a %U:%G" /usr/local/lib/noobia/senses/camera/lynx_sense_camera.py;
  pgrep -af lynx_sense_camera | head -2 || echo "camera sense NOT running";
  ls -l /etc/lynx/disable-camera-capture /etc/noobia/camera.disable 2>&1 | tail -2'
```

Expected: sense = `4fd8bbc1…` (the 813d099 baseline this replaces), frame =
`6622c0ef…`, lib = `58aceebe…`, mode `600 root:root`, and the camera sense
**not running** (if it IS running, note it — the install step restarts only in
that case).

## Install (Aria; every step printed; no reboot/poweroff)

1. **Backup:**
   ```sh
   mkdir -p /var/lib/noobia/backup/camera-drop-20261204
   cp -a /usr/local/lib/noobia/senses/camera/lynx_sense_camera.py /var/lib/noobia/backup/camera-drop-20261204/
   ```
2. **Install:** copy repo `lynx/senses/camera/lynx_sense_camera.py` to
   `/usr/local/lib/noobia/senses/camera/lynx_sense_camera.py`;
   `chown root:root; chmod 600`; `sha256sum` must equal `c5db9437…`;
   `python3 -m py_compile lynx_sense_camera.py` must pass.
3. **Hermetic drop-logic probe (before any restart)** — proves the fixed file
   drops a failing camera after 3× and keeps the other running, then pauses on
   the last failure (the exact 813d099 bug this fixes). It mocks
   `import_sense`/`emit_line`/`frame`, so it touches no syslog and no live
   camera. (Validated 2026-12-04: PASSES on `c5db9437…`, FAILS on the
   `4fd8bbc1…` 813d099 baseline which yields `dropped=["wide","wide","wide","wide"]`.)
   ```sh
   python3 - <<'PY'
   import importlib.util, tempfile, os
   from pathlib import Path
   p = "/usr/local/lib/noobia/senses/camera/lynx_sense_camera.py"
   spec = importlib.util.spec_from_file_location("lynx_sense_camera", p)
   m = importlib.util.module_from_spec(spec); spec.loader.exec_module(m)
   class _S:
       @staticmethod
       def format_line(*a, **k): return "line"
       @staticmethod
       def emit(*a, **k): return None
   m.import_sense = lambda: _S()
   m.emit_line = lambda s, pr, sn, ev, fields=None, text="", dry_run=False: f"NOOBIA P{pr} {sn} {ev}"
   m.frame.CAMERAS = {"wide": {}, "front": {}}
   m.frame.disabled = lambda: None
   m.FRONT_WITH_EVERY_LOOK = True
   d = tempfile.mkdtemp(); sf = os.path.join(d, "state.json")
   bad  = {"ok": False, "busy": False, "error": "no frame within 9 s"}
   good = {"ok": True, "camera": "front", "objects": [{"label": "cat", "confidence": 0.9}],
           "items": "cat(0.9)", "labels": ["cat"], "caption": ""}
   def look_fail_wide(wait_s=0.0, camera="wide"):
       return bad if camera == "wide" else good
   def look_all_bad(wait_s=0.0, camera="wide"):
       return bad
   # Phase 1: wide fails 3x -> dropped; front keeps running.
   for t in range(6):
       r, code = m.run(state_file=sf, look=look_fail_wide, now=1000 + 60*t, boot="probe")
       assert code == 0
   st = m.load_state(Path(sf))
   assert st.get("dropped") == ["wide"], st
   print("PHASE1 OK: wide dropped after 3 failures ->", st.get("dropped"))
   # Phase 2: front also fails 3x -> sense off for this boot.
   for t in range(6, 10):
       r, code = m.run(state_file=sf, look=look_all_bad, now=1000 + 60*t, boot="probe")
       assert code == 0
   st = m.load_state(Path(sf))
   assert st.get("off") is True, st
   print("PHASE2 OK: front failed 3x -> sense off ->", st.get("off"))
   print("DROP FIX PROBE OK")
   PY
   ```
   → `DROP FIX PROBE OK`.

## Verify

- Installed hash == `c5db9437…`, mode `600 root:root`.
- If the camera service **was** running before the install:
  `rc-service lynx-camera-sense stop` (confirm the old PID is gone —
  explicit-kill fallback per #785), then `rc-service lynx-camera-sense start`
  (new PID alive). If it was **not** running, do **not** start it (separate
  decision).
- When the sense next runs (now or on a later start), tail
  `/var/log/lynx-camera-sense.log`: a failing camera now logs **one**
  `P3 … unavailable cam=…` and then stops being touched, instead of a
  repeated failure line every minute.
- `python3 lynx/tools/selftest/lynx_selftest.py run` (Nexus): camera
  assertion unchanged / passes; no new failures introduced.

## Disable / Rollback

- **Disable the camera** (its built-in switch): `touch
  /etc/lynx/disable-camera-capture` (or `/etc/noobia/camera.disable`); the
  sense then skips quietly. Remove the file to re-enable.
- **Rollback:** restore the backup
  ```sh
  cp -a /var/lib/noobia/backup/camera-drop-20261204/lynx_sense_camera.py \
        /usr/local/lib/noobia/senses/camera/
  chmod 600 /usr/local/lib/noobia/senses/camera/lynx_sense_camera.py
  ```
  then restart (only if it was running). Verify the hash is back to
  `4fd8bbc1…`. Consequence: a failing camera is hammered again (the
  pre-existing 813d099 behaviour) — a known regression, not new damage.
