# Lynx install packet — camera sense: restore dropped-camera protection + Nexus-outage tolerance (2026-12-04, rev 3)

**What is wrong:** live Lynx runs the **813d099** camera sense (`4fd8bbc1…`,
"dual-camera everywhere"). Two real bugs, both hit hard during the 18:04–18:31
Noobia-AP outage on 2026-12-04:

1. **A Nexus/network outage is counted as a camera failure.** The log holds
   **54** `camera unavailable … Nexus detection unreachable` lines from that
   window, and `state["dropped"]` accumulated to **46** entries (both cameras,
   duplicated). 813d099 has no special case for `"Nexus detection unreachable"`
   — the network was down, not the cameras.
2. **A failing camera is hammered, never really dropped.** `run()` appends to
   `state["dropped"]` with no de-duplication (it reached `["wide","front",…`×46`…]`)
   and keeps re-looking every minute, spamming an `unavailable` line each cycle
   — against the sense's own documented promise: "a camera that keeps failing is
   dropped for the boot; the others go on."

Banshee's **0cc8ef7** restored the per-camera drop/pause and re-gated front on
`FRONT_WITH_EVERY_LOOK`. **Gwyn's ebbca23** (on top of it) adds exactly the two
outage fixes: (a) `"Nexus detection unreachable"` is now *waited out* like
"not prepared" — **no failure count, no drop** — and (b) the `dropped` list is
de-duplicated (a camera appears at most once). Dushich reviewed 0cc8ef7 (forge
note **#837**) and re-verified ebbca23's probe; `test_lynx_sense_camera` is now
**30/30** (incl. the new `test_nexus_unreachable_is_not_a_failure`).

**Blind-her risk (why a state reset is in this packet):** the live state
`/var/lib/noobia/senses/camera/state.json` currently holds `dropped = [front,
wide] ×23 = 46`. The old 813d099 code **ignores** `dropped` (which is why Lynx
still sees today), but the new ebbca23 code **honours** it. Installing the new
sense *without* resetting that state would leave both cameras "dropped for this
boot" → `plan` empty → `off=True` → **Lynx blind until the next reboot**. This
packet therefore also does a **one-time, backed-up, targeted state reset**
(`dropped=[]`, `off=False`, `cam_failures={}`; `boot`/`last_seen`/`turn`
preserved).

**Stop before reset (Gwyn's approval condition):** that reset is only safe once the old sense is stopped **and confirmed gone**: the running 813d099 process re-saves its in-memory state — including the 46-entry `dropped` list — every cycle, so a reset done while it is alive would be clobbered immediately. The install steps below therefore stop the sense and confirm it is gone *before* touching `state.json`; the existing 644 state mode is kept.

**Scope:** deploy the reviewed drop-restoration + outage tolerance, and clear
the outage-polluted state. This packet ships **only** `lynx_sense_camera.py`
plus a one-time state-file reset. It does **not** restore the macro close-up
(open decision for Tom — see #837).

**Author:** Dushich (reviews #837 + ebbca23 re-check). **Reviewer:** Gwyn (or
Banshee). **Installer:** Aria.

**Principle 10:** no reboot, no poweroff. The camera sense **is running**
(supervise-daemon PID 30773, python PID 30774 at preflight; python PID
21383 after the 2026-12-04 install); this packet does **one**
userland restart of that single service, under its existing respawn cap
(`respawn_max=3`/900 s). The log only records failures, so it went quiet at
18:31 even though the process is alive.

## Files (repo blob at HEAD `ebbca23`, SHA-256)

```
90d218c99a45f395cd931869ad070421c60b36cb1b878ce58f8370a96fd86c58  lynx/senses/camera/lynx_sense_camera.py  -> /usr/local/lib/noobia/senses/camera/lynx_sense_camera.py  (600 root:root)
```

Also touched (data, not code): `/var/lib/noobia/senses/camera/state.json`
(one-time reset, backed up first).

Dependencies are already current on Lynx (verified 2026-12-04) and are NOT
shipped: `lynx_camera_frame.py` = `6622c0ef…`, and the shared
`lynx_senses_lib.py` (the schema-3 fix from #835) = `58aceebe…`.

Repo-side tests (Nexus, 2026-12-04, all OK): `test_lynx_sense_camera` **30/30**
— incl. the drop/pause path
`test_a_failing_camera_is_dropped_the_other_goes_on_then_pause`, the new outage
test `test_nexus_unreachable_is_not_a_failure`, and the two aligned tests
`test_uses_wide_rear_camera` / `test_caption_only_scene_spoken_on_transition`.
(0cc8ef7 was 29/29; ebbca23 adds one test → 30/30.)

## Live baseline (verified on Lynx 2026-12-04, 19:31)

```
4fd8bbc19aa82e0ecf8b63c48c3e3848b18ebc4dfdf68ab08e28c2211e996a11  /usr/local/lib/noobia/senses/camera/lynx_sense_camera.py   600 root:root   (813d099 baseline — what we replace)
6622c0ef68117f7bf2026d0b2ddf885ab457da83e8bc48d2436794a039daf8f7  /usr/local/lib/noobia/senses/camera/lynx_camera_frame.py    (current, no change)
58aceebe525e7519e79b4ea0ba0838df2e22cee09d813d8fca467806fe3a7509  /usr/local/lib/noobia/senses/common/lynx_senses_lib.py       (current, no change)

/var/lib/noobia/senses/camera/state.json   644 root:root   boot=1f727d50… off=False turn=0
      cam_failures={"front":0,"wide":0}   dropped=<46 entries: front×23 + wide×23>   last_seen={} (empty)
/var/log/lynx-camera-sense.log   600 root:root   54 "Nexus detection unreachable" lines, last at 18:31:08

/etc/init.d/lynx-camera-sense   supervisor=supervise-daemon, command=python3 …/lynx_sense_camera.py --loop --every 60,
      respawn_delay=30 respawn_max=3 respawn_period=900;  linked into the default runlevel
      RUNNING: supervise-daemon PID 30773  +  python PID 30774
no disable switch present (/etc/lynx/disable-camera-capture, /etc/noobia/camera.disable)
```

## Preflight (read-only; abort on mismatch and re-baseline)

```sh
python3 lynx/tools/lynx_remote.py run '
  sha256sum /usr/local/lib/noobia/senses/camera/lynx_sense_camera.py
             /usr/local/lib/noobia/senses/camera/lynx_camera_frame.py
             /usr/local/lib/noobia/senses/common/lynx_senses_lib.py;
  stat -c "%a %U:%G" /usr/local/lib/noobia/senses/camera/lynx_sense_camera.py;
  echo "-- state file --";
  stat -c "%a %U:%G" /var/lib/noobia/senses/camera/state.json;
  cat /var/lib/noobia/senses/camera/state.json;
  echo "-- procs --";
  pgrep -af lynx_sense_camera.py || echo "camera sense NOT running";
  echo "-- disable switches --";
  ls -l /etc/lynx/disable-camera-capture /etc/noobia/camera.disable 2>&1 | tail -2'
```

Expected: sense = `4fd8bbc1…` (the 813d099 baseline this replaces), frame =
`6622c0ef…`, lib = `58aceebe…`, sense mode `600 root:root`; **state `dropped`
with ≥1 entry (currently 46)**, `off` false; **camera sense RUNNING**
(supervise-daemon + python PIDs present); no disable switch. If the sense is
*not* running, or `dropped` is already empty, note it and re-baseline before
installing — the install steps still work, but record what you observed.

## Install (Aria; every step printed; no reboot/poweroff)

1. **Backup** (both the code we replace and the state we reset):
   ```sh
   BK=/var/lib/noobia/backup/camera-drop-20261204; mkdir -p "$BK"
   cp -a /usr/local/lib/noobia/senses/camera/lynx_sense_camera.py "$BK/"
   cp -a /var/lib/noobia/senses/camera/state.json "$BK/"
   ls -l "$BK"
   ```
2. **Stop the (running) sense and confirm it is gone** — never trust a
   bare `rc-service restart` (#785); and this must precede the state
   reset, because the running old process re-saves its in-memory state
   (including the polluted `dropped` list) every cycle and would
   clobber it. Confirm **no** worker remains — not just the old PID; a
   respawned one would still write state:
   ```sh
   OLDPID=$(pgrep -f "lynx_sense_camera.py --loop" | head -1)
   rc-service lynx-camera-sense stop
   for i in 1 2 3 4 5 6 7 8 9 10; do kill -0 "$OLDPID" 2>/dev/null || break; sleep 1; done
   kill -0 "$OLDPID" 2>/dev/null && { echo "old PID still alive -> explicit kill"; kill "$OLDPID"; }
   pgrep -af "lynx_sense_camera.py --loop" || echo "old python PID gone"
   ```
   → `old python PID gone` (no `lynx_sense_camera.py --loop` worker left).
3. **Install the sense:** copy repo `lynx/senses/camera/lynx_sense_camera.py`
   to `/usr/local/lib/noobia/senses/camera/lynx_sense_camera.py`;
   `chown root:root; chmod 600`; `sha256sum` **must equal `90d218c9…`**;
   `python3 -m py_compile lynx_sense_camera.py` must pass.
4. **Reset the outage-polluted state** (targeted; preserves `boot`,
   `last_seen`, `turn`; keeps the existing mode/owner; atomic write). This is
   what stops the new code from blinding her:
   ```sh
   python3 - <<'PY'
   import json, os, stat, tempfile
   p = "/var/lib/noobia/senses/camera/state.json"
   with open(p) as f:
       d = json.load(f)
   before = {k: d.get(k) for k in ("dropped", "off", "cam_failures", "boot", "turn")}
   d["dropped"] = []
   d["off"] = False
   d["cam_failures"] = {}
   st = os.stat(p)
   fd, tmp = tempfile.mkstemp(dir=os.path.dirname(p), prefix=".state.")
   try:
       with os.fdopen(fd, "w") as f:
           json.dump(d, f, indent=2)
           f.write("\n")
           f.flush(); os.fsync(f.fileno())
       os.chmod(tmp, stat.S_IMODE(st.st_mode))
       os.chown(tmp, st.st_uid, st.st_gid)
       os.replace(tmp, p)
   except BaseException:
       os.unlink(tmp); raise
   print("STATE before:", before)
   print("STATE after :", {k: d.get(k) for k in ("dropped", "off", "cam_failures", "boot", "turn")})
   PY
   stat -c "%a %U:%G  %n" /var/lib/noobia/senses/camera/state.json
   ```
   → `STATE before:` shows `dropped` with 46 entries; `STATE after:` shows
   `dropped=[]`, `off=False`, `cam_failures={}`, same `boot`/`turn`; mode
   unchanged (644 root:root).
5. **Hermetic probe (while the sense is stopped)** — proves the installed file (i)
   drops a genuinely failing camera after 3× and keeps the other running, then
   pauses on the last failure, and (ii) does **not** count or drop a
   `Nexus detection unreachable` outage. It mocks `import_sense`/`emit_line`/
   `frame`, so it touches no syslog and no live camera. (Validated 2026-12-04:
   PASSES on `90d218c9…`; FAILS on the `4fd8bbc1…` 813d099 baseline, which
   yields `dropped=["wide","front",…×46…]` and `cam_failures` counting the
   outage.) Run on Lynx:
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
   down = {"ok": False, "busy": False, "error": "Nexus detection unreachable: URLError"}
   def look_fail_wide(wait_s=0.0, camera="wide"):
       return bad if camera == "wide" else good
   def look_all_bad(wait_s=0.0, camera="wide"):
       return bad
   # Phase 1: a real failing camera (wide) drops after 3x; front keeps running.
   for t in range(6):
       r, code = m.run(state_file=sf, look=look_fail_wide, now=1000 + 60*t, boot="probe")
       assert code == 0
   st = m.load_state(Path(sf))
   assert st.get("dropped") == ["wide"], st
   print("PHASE1 OK: wide dropped after 3 real failures ->", st.get("dropped"))
   # Phase 2: front also fails 3x -> whole sense off for this boot.
   for t in range(6, 10):
       r, code = m.run(state_file=sf, look=look_all_bad, now=1000 + 60*t, boot="probe")
       assert code == 0
   st = m.load_state(Path(sf))
   assert st.get("off") is True, st
   print("PHASE2 OK: front failed 3x -> sense off ->", st.get("off"))
   # Phase 3 (ebbca23): a Nexus-detection outage is NOT a failure — no count,
   # no drop, no pause, even over 30 minutes — and the first good look works.
   d2 = tempfile.mkdtemp(); sf2 = os.path.join(d2, "state.json")
   for t in range(30):
       r, code = m.run(state_file=sf2, look=lambda wait_s, camera="wide": down, now=1000 + 60*t, boot="outage")
       assert code == 0
   st = m.load_state(Path(sf2))
   assert st.get("dropped", []) == [], st
   assert st.get("off") is False, st
   assert st.get("cam_failures", {}) in ({}, {"wide": 0, "front": 0}), st
   r, code = m.run(state_file=sf2, look=look_fail_wide, now=2900, boot="outage")
   assert code == 0 and r.get("available") is True, r
   print("PHASE3 OK: 30-min Nexus outage drops nothing / counts nothing; recovery works")
   print("DROP FIX PROBE OK (incl. Nexus-unreachable non-failure)")
   PY
   ```
   → `DROP FIX PROBE OK (incl. Nexus-unreachable non-failure)`.
6. **Start the sense and confirm a new PID:**
   ```sh
   rc-service lynx-camera-sense start
   sleep 2; pgrep -af "lynx_sense_camera.py --loop"
   ```
   → a **new** python PID present (respawn cap intact).

## Verify

- Installed sense hash == `90d218c9…`, mode `600 root:root`;
  `python3 -m py_compile` clean.
- State after reset: `dropped=[]`, `off=False`, `cam_failures={}`,
  `boot`/`turn` preserved; mode still 644 root:root.
- Service running with a **new** python PID (respawn cap intact).
- Let it run one or two cycles (≈1–2 min). The AP is back and Nexus detection
  is reachable, so the next look should succeed and the log should stay quiet
  (no `unavailable` spam). A *genuinely* failing camera would now log **one**
  `camera unavailable cam=…` line (the live harness maps it to the configured
  `camera.unavailable` priority, `P20` in the log) and then be skipped for the
  boot — not a line every minute.
- `python3 lynx/tools/selftest/lynx_selftest.py run` (Nexus): camera assertion
  unchanged / passes; no new failures introduced.

## Disable / Rollback

- **Disable the camera** (built-in switch): `touch
  /etc/lynx/disable-camera-capture` (or `/etc/noobia/camera.disable`); the
  sense then skips quietly. Remove the file to re-enable.
- **Rollback:** restore both backups
  ```sh
  BK=/var/lib/noobia/backup/camera-drop-20261204
  cp -a "$BK/lynx_sense_camera.py" /usr/local/lib/noobia/senses/camera/
  chmod 600 /usr/local/lib/noobia/senses/camera/lynx_sense_camera.py
  cp -a "$BK/state.json" /var/lib/noobia/senses/camera/state.json
  ```
  then restart (stop + confirm-gone as in step 2, then start +
  confirm-new-PID as in step 6). Verify the sense
  hash is back to `4fd8bbc1…`. Consequence: a failing camera / a Nexus outage
  is hammered and counted again (the pre-existing 813d099 behaviour) — a known
  regression, not new damage; the old code ignores `dropped`, so she is not
  blinder than before.

## Status

- 2026-12-04: Gwyn approved rev 2 with one condition — the state reset
  must come **after** stop and confirm-gone, because the running old
  process re-saves its in-memory state every cycle (a reset done while it
  is alive is clobbered); the 644 state mode is fine.
- rev 3 (this revision) reorders the install steps exactly that way: stop
  + confirm-gone (step 2) precedes the state reset (step 4); start +
  confirm new PID is step 6.
- Installed by Aria on 2026-12-04 (forge note **#841**): the state reset
  was performed only after the old camera PID was confirmed gone; new
  PID **21383**; both cameras succeeded in the first live cycle, `dropped`
  empty, no new `unavailable` lines; hermetic outage/drop probe passed;
  backup retained.
