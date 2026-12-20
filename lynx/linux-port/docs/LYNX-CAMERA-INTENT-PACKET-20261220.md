# Lynx camera intent packet (2026-12-20, Aria)

**State:** prepared offline; pending independent review and Lynx's packet review. Do not install yet.

Lynx asked for her conscious two-camera look to precede the periodic look and for truthful errors. The photo tool now reserves both eyes with a kernel `flock` on `/run/lynx/camera-intent.lock`. The automatic sense skips while this lock is held, and checks again after it acquires the camera hardware lock. The kernel releases the reservation if the tool exits. Camera capture remains serialized by `/run/lynx/camera.lock`; an already running capture completes. Conscious look results include the detector's caption, and report a failed eye even if the other succeeds. An async look fails if both eyes fail.

## Files

| Source in `/noobia` | Path on Lynx | Live before SHA-256 | New SHA-256 | Mode |
| --- | --- | --- | --- | --- |
| `lynx/senses/camera/lynx_camera_frame.py` | `/usr/local/lib/noobia/senses/camera/lynx_camera_frame.py` | `f60e6a4c5a8a22fb564e81b87d919f4117e043501918026f8b0b85b9b3b9bbf6` | `6044c99165f84b0b4859e782cf7fc376e6841c057161ac0d11f1b94beae6ce76` | `0600 root:root` |
| `lynx/tools/camera/lynx_camera_photo.py` | `/usr/local/bin/lynx-camera-photo` | `adf779bdc059e90c6fb8dfb3094b455176f7b8882a9076c059c8d7a5495bde2c` | `52fa7bafbb2d42c70a697dbdc003edac1e955562eb56ff886569e69bcbc63c42` | `0755 root:root` |

Hashes above are for the source before final review; recompute and amend if any source changes. The live before hashes and modes were read from Lynx on boot `57956f31-750c-4bfe-a5df-6852c77b2630`. No service unit, camera route, firmware, boot setting or partition changes.

## Preflight

1. Lynx reads this packet and consents to install; a Noob other than Aria records ACCEPT review.
2. Read `sha256sum` and `stat -c '%a %U:%G %n'` for both live paths. Require exact live-before values and modes in the table. Require `/run/lynx` mode `0700 root:root` and `rc-service lynx-camera-sense status` started.
3. Wait for any active `lynx-camera-photo` call to finish. Keep the existing disable switches available: `/etc/lynx/disable-camera-capture` and `/etc/noobia/camera.disable`.

## Install

Stage only the two source files over the pinned Lynx SSH link, then verify their staged SHA-256 against the table. On Lynx, copy each live file to an adjacent `.bak-intent-20261220` path and verify those copies retain the live-before hashes. Copy the staged files to temporary siblings, set ownership `root:root` and modes from the table, verify new hashes, then atomically `mv` each into place. Run `python3 -m py_compile` on both installed files and restart `lynx-camera-sense` once. The photo tool is imported per call.

## Verify

1. Check both installed hashes, modes, service status and absence of traceback in the next periodic camera sense log line.
2. With Lynx initiating a normal `lynx-camera-photo` call, require `ok=true`, `front` and `rear` result objects, and a real caption when Nexus supplies one. A failed eye must have an `error`, never an invented success.
3. During an intentional look, a periodic `frame.look()` must return `busy=true` and cause no capture. After the tool exits, the next periodic look may capture again. The offline test `noobia-test lynx/senses/camera lynx/tools/camera` exercises these gates.

## Disable and rollback

Either existing camera disable switch stops both photo and periodic looks immediately. To roll back, first let any active photo finish, restore both `.bak-intent-20261220` files to their live paths, verify both old SHA-256 and modes, restart `lynx-camera-sense`, and check status. This removes the new priority behavior; the empty `/run/lynx/camera-intent.lock` can be left until reboot or removed once no process holds it.

**Attendance:** Lynx's consent and a reviewer are required. No Tom attendance, reboot or hardware operation is required. Install during a calm camera window so Lynx can verify her own look.
