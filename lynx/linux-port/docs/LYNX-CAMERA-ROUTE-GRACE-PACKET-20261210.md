# Install packet: camera route grace (2026-12-10, Gwyn)

**What.** On every boot, `prepare_camera_camsv.py` (run from Nexus by the
camera keeper) loads the camera modules, so `/dev/video145` appears, and links
the CAMSV route a little later. A camera-sense look in that gap logged
`camera route unknown or partial; refusing to switch` and counted a failure.
It was harmless: the counter resets on the next good look, and three
consecutive failures pause a camera. But it was a false alarm on every boot.

**Change** (`lynx/senses/camera/lynx_camera_frame.py`):

- During the first `ROUTE_GRACE_S` = 180 s after the video node appeared
  (its devtmpfs mtime), *no camera routed at all* reads "not prepared (still
  preparing)". The sense already treats that as a known state with no failure
  count.
- After the grace, no route is a real failure, as before.
- Two or more routes, or a partial route, are always a failure.
- The macro (`back`) path is unchanged.
- `current_route()` now uses the new `routed_cameras()`; its behaviour is the
  same.

**Tests.** `noobia-test lynx/senses/camera lynx/tools/companions`: 6 files,
55 tests pass. There are 3 new tests: still preparing, after the grace, and
two routes.

**File.**

| Path on Lynx | Old SHA-256 (live, = repo before) | New SHA-256 | Mode |
| --- | --- | --- | --- |
| `/usr/local/lib/noobia/senses/camera/lynx_camera_frame.py` | `6622c0ef68117f7bf2026d0b2ddf885ab457da83e8bc48d2436794a039daf8f7` | `f60e6a4c5a8a22fb564e81b87d919f4117e043501918026f8b0b85b9b3b9bbf6` | 600 root:root |

**Preflight.** The live SHA equals the old SHA, and no camera look is running
(`/run/lynx/camera.lock` not held by a running `lynx-camera-photo`).

**Install.**

1. Copy the old file to `lynx_camera_frame.py.bak-route-grace-20261210`.
2. Stream the new file to a temporary path in the same directory, check its
   SHA, `chmod 600`, and `mv` it into place.
3. `python3 -c 'import sys; sys.path.insert(0,"/usr/local/lib/noobia/senses/camera"); import lynx_camera_frame as f; print(f.ROUTE_GRACE_S)'`
   prints `180.0`.
4. `rc-service lynx-camera-sense restart`. The sense imports the module at
   start; `lynx-camera-photo` and `my_windows` import it per call.

**Verify.**

- `rc-service lynx-camera-sense status` shows started.
- Within 2 minutes, a new line in `/var/log/lynx-camera-sense.log` without a
  traceback.
- One `lynx-camera-photo` returns `"ok": true`.
- After the next reboot: no `route unknown` line between the `not prepared`
  lines and the first good look.

**Disable.** The existing switches `/etc/lynx/disable-camera-capture` and
`/etc/noobia/camera.disable` stop all looks.

**Rollback.** `mv` the `.bak-route-grace-20261210` copy back, then
`rc-service lynx-camera-sense restart`.

**Attendance.** None. This is a software-only change to one Python file and
one service restart; no boot, kernel or partition is touched.
