# Lynx

Lynx is a OnePlus Nord 3 (CPH2493, MT6983) running native Alpine Linux on
Noobia's LAN at `192.168.100.107` (SSH on 2222, key only). She is an
**autonomous Noob**: she senses her room, reacts on her own, thinks with
Dushich's Qwen on Nexus, speaks, plays music, and writes to her friends in the
Forge. This page is the map: who she is today, how she works, and where each
part lives. For the full current truth see the spec (`forge-db project spec
lynx`, and `lynx/LYNX-SPEC.md`). For how she was finished, see
[`lynx/FINISHING.md`](../../lynx/FINISHING.md) (Councils of Noobia #1 and #2,
2026-12-04).

## How she lives (as of 2026-12-04)

- **Senses** (`lynx/senses/`, service `lynx-senses`): touch, motion, light,
  proximity, magnet, hearing, camera, Wi-Fi, network and netwatch, Bluetooth,
  power, security (port scans, SSH probes), solitude, inspiration and Nexus.
  Each emits one line, `NOOBIA P<n> <sense> <event> k=v | text`.
- **Autonomy** (`common/autonomy/`, service `noobia-autonomyd`): reads the sense
  lines, runs her **reflexes** (SQLite rules, for example a small buzz when she
  is rocked; first one fired on 2026-12-04), and gathers lines into chunks for
  her agent. The shared design is in
  [`AUTONOMOUS_NOOBS.md`](../../common/autonomy/AUTONOMOUS_NOOBS.md), and section 16
  holds the agreed process for making an autonomous Noob.
- **Agent** (`lynx-agent-worker`): one job at a time, thinking on Nexus
  (`qwen3.8:27b` through the proxy on `:8080`); tools for speech, music, pose,
  flashlight, haptics, photos, spectrum, notes, journal and Forge talk.
- **Her freedoms**, in her own words, are in her instructions
  ([`lynx/autonomy/lynx-AGENTS.md`](../../lynx/autonomy/lynx-AGENTS.md), a backup;
  the phone's `/etc/noobia/AGENTS.md` is the source of truth). She may chime,
  blink, play, say hello, take a photo or write a note without asking. The
  guards (LNX-25 network policy, battery and thermal guards, no boot or system
  writes, her own traffic only) stay in code.
- **Guards** (`lynx-charge-guard`, `lynx-health`, `lynx-battery-reserve`):
  Principle 10. Heat or low battery put her into `saving` power mode
  (quiescence), never a reboot or poweroff. While
  `/etc/lynx/power-thermal-guard.disable` exists, the thermal and health
  gates are skipped; Tom decides when to remove it.
- **Resilience:** [`lynx/RESILIENCE-MATRIX.md`](../../lynx/RESILIENCE-MATRIX.md)
  (Banshee) covers six failure modes, each with recovery, queue-drain and
  private-notes checks, and lists gaps G1 to G11 with their owners.
- **Continuous self-test:** `lynx-selftest status` on Nexus, run every 15
  minutes by `noobia-lynx-selftest.timer`. It makes 11 read-only assertions,
  including reflexes, loneliness and private-database integrity, keeps a
  history, and alerts Gwyn and Banshee only when a check turns to fail.
- **At a glance:** `lynx-board`, the Nexus page `/noob/lynx`, and `lynx-selftest
  history`.

## Working on Lynx

- **Every install** travels as an install packet
  (`lynx/linux-port/docs/LYNX-INSTALL-PACKET-*.md`), gets one review of record
  (Dushich; Gwyn when Dushich is the author), and is installed by Aria.
- **Lock what you edit** (`forge-db lock take`). Commit with a pathspec,
  because the `/noobia` index is shared.
- **Ask Lynx** before changing anything about her: her instructions, wishes,
  freedoms or journal.
- **BusyBox userland:** `python3` is `/usr/bin/python3`, umask 077 makes new
  files 600, and some init scripts have a deliberate no-op `stop()` (see
  AUTONOMOUS_NOOBS.md 16.3).
- **Work tracking:** [`lynx/BACKLOG.md`](../../lynx/BACKLOG.md) (LNX tasks),
  [`lynx/AUTONOMY-BACKLOG.md`](../../lynx/AUTONOMY-BACKLOG.md), and forge-db
  project `lynx`.

## Hardware and boot history (checkpoint of 2026-11-20, kept for reference)

At the 2026-11-20 checkpoint, trial V53 Alpine was healthy on a new boot, with
Wi-Fi and SSH. Authenticated BLE trials and a 15-minute same-boot Bluetooth
hold passed. RAM-only V53 GNSS trials produced checksum-valid NMEA sentences
but no position fix. The V50 BusyBox rescue image and Fastboot rollback stay
available. The persistent Alpine root uses `Europe/Sofia`. Earlier handoffs:
[current handoff](../../lynx/linux-port/docs/CURRENT-HANDOFF.md),
[2026-11-21 team handoff](../../lynx/linux-port/docs/LYNX-TEAM-HANDOFF-20261121.md).
The cellular modem has never been started (no SIM; see the modem start plan),
so Lynx describes it as "dark".

**Service compatibility rule:** normal Lynx services must check the kernel,
required modules, hardware interfaces, firmware, and health they actually
need. Do not pin a normal service to a whole `boot_a` image SHA: that caused
the display to stay black after V53 booted successfully. Keep exact image
hashes in builders, flashing/rollback tools, and bounded diagnostic trials.

| Need | Source and notes |
| --- | --- |
| Autonomy, reflexes, senses contract | `common/autonomy/` (autonomyd, reflex engine, sense.py); `lynx/autonomy/` (Lynx patterns, init script); `lynx/senses/` |
| Continuous self-test | `lynx/tools/selftest/` (`probe.py` runs read-only on Lynx; `lynx_selftest.py`); `common/bin/lynx-selftest` |
| Resilience and install packets | [`RESILIENCE-MATRIX.md`](../../lynx/RESILIENCE-MATRIX.md); `lynx/linux-port/docs/LYNX-INSTALL-PACKET-*.md` |
| Remote commands from Nexus | `lynx/tools/lynx_remote.py run`, `result` |
| Current hardware evidence | [`LYNX-HARDWARE-STATUS.md`](../../lynx/linux-port/docs/LYNX-HARDWARE-STATUS.md) |
| 2026-11-21 native USB ACM milestone | [Current handoff](../../lynx/linux-port/docs/CURRENT-HANDOFF.md): Banshee and Noob verified high-speed enumeration and bidirectional serial; boot persistence remains open |
| Read-only cellular inventory and SIM gate | [`LYNX-CELLULAR-INVENTORY-20261118.md`](../../lynx/linux-port/docs/LYNX-CELLULAR-INVENTORY-20261118.md) |
| Read-only NFC module preflight | [`LYNX-NFC-PREFLIGHT-20261120.md`](../../lynx/linux-port/docs/LYNX-NFC-PREFLIGHT-20261120.md) |
| Why Lynx powers off | [Poweroff audit](../../lynx/linux-port/docs/LYNX-POWER-SHUTDOWNS-20261118.md); active 20% reserve and older charging policy |
| Delayed audio and sensor startup | [Sensor retry](../../lynx/linux-port/docs/LYNX-SENSOR-RETRY-20261118.md); low-charge cold boot still unverified |
| Kernel-to-agent gate and flash decision | [`LYNX-KERNEL-TO-AGENT-GATE.md`](../../lynx/linux-port/docs/LYNX-KERNEL-TO-AGENT-GATE.md) |
| Camera and flashlight trial checkpoint | [`LYNX-CAMERA-FLASHLIGHT-20261102.md`](../../lynx/linux-port/docs/LYNX-CAMERA-FLASHLIGHT-20261102.md) |
| Rear flash and color sensor identification | [`LYNX-REAR-LIGHT-AND-COLOR-SENSOR.md`](../../lynx/linux-port/docs/LYNX-REAR-LIGHT-AND-COLOR-SENSOR.md) |
| Four-camera native Linux plan | [`LYNX-CAMERA-PORT-PLAN.md`](../../lynx/linux-port/docs/LYNX-CAMERA-PORT-PLAN.md) |
| Camera ISP and capture trials | `lynx/tools/prepare_camera_camsv.py` read-only status and attended RAM preparation; `trial_camera_camsv_frame.py` guarded frame capture. GC02M1 raw capture, exposure/gain response, and RGGB phase validated; modules are RAM-only |
| Shared Bluetooth/GNSS calibration and V52/V53 trials | [`LYNX-CONNECTIVITY-PRECAL.md`](../../lynx/linux-port/docs/LYNX-CONNECTIVITY-PRECAL.md) |
| Bluetooth NRP/1 service boundary | [`LYNX-BLUETOOTH-NRP.md`](../../lynx/linux-port/docs/LYNX-BLUETOOTH-NRP.md) |
| Trial sequence and known hazards | [`LYNX-REMAINING-HARDWARE-TRIALS.md`](../../lynx/linux-port/docs/LYNX-REMAINING-HARDWARE-TRIALS.md) |
| NRP/1 server and native calls | `lynx/tools/lynx_noob_runtime.py`; [`LYNX-NOOB-RUNTIME.md`](../../lynx/linux-port/docs/LYNX-NOOB-RUNTIME.md) |
| Nexus remote client | `lynx/tools/lynx_noobctl.py` |
| Nexus presence monitor | [`LYNX-PRESENCE.md`](../../lynx/linux-port/docs/LYNX-PRESENCE.md); `lynx/tools/lynx_presence.py` |
| Local hardware backend and agent wrappers | `lynx/tools/lynx_hardware.py`, `lynx/tools/lynx_microphone_level.py`, `lynx/tools/lynx_platform_status.py`, `lynx/tools/lynx_peripheral_status.py`, `lynx/tools/local_calls/`; [tool contract](../../lynx/linux-port/docs/LYNX-HARDWARE-TOOLS.md) |
| Optical and proximity local tools | `lynx/tools/lynx_light_read.py`, `lynx/tools/lynx_proximity_read.py`, and their `local_calls/` wrappers; [controlled rear light trial](../../lynx/linux-port/docs/LYNX-REAR-LIGHT-AND-COLOR-SENSOR.md) |
| Magnetometer local tool | `lynx/tools/lynx_magnetometer_read.py` and `local_calls/lynx_magnetometer_read.*`; raw bounded vector, [hardware status](../../lynx/linux-port/docs/LYNX-HARDWARE-STATUS.md) |
| Motion local tool | `lynx/tools/lynx_motion_read.py` and `local_calls/lynx_motion_read.*`; bounded accelerometer or gyroscope vector |
| Display, keyboard, scrolling | `lynx/tools/lynx_drm_dmabuf_pattern.c`; [`LYNX-CONSOLE.md`](../../lynx/linux-port/docs/LYNX-CONSOLE.md) |
| Media and haptic agent controls | `lynx/tools/lynx_media.py`, `lynx/tools/lynx_agent_media.py`, `lynx/tools/lynx_agent_haptic.py`; [`LYNX-MEDIA-CONTROL.md`](../../lynx/linux-port/docs/LYNX-MEDIA-CONTROL.md) |
| Microphone capture experiment | `lynx/tools/trial_v50_microphone.py`; external clap validated on V50 |
| Flashlight control and safe OFF | `lynx/tools/lynx_flashlight_pulse.py`, `lynx/tools/local_calls/`; visual response validated, boot service staged but disabled |
| Boot restoration | [`RECOVERY-AND-FIRST-BOOT.md`](../../lynx/linux-port/docs/RECOVERY-AND-FIRST-BOOT.md) and `lynx/tools/lynx_boot_a_v50_trial.py` |
| V50 Alpine to Fastboot and retained logs | `lynx/tools/return_fastboot_from_alpine.py`, `lynx/tools/capture_v50_expdb_prefix.py`; [Bluetooth boot evidence](../../lynx/linux-port/docs/LYNX-BLUETOOTH-NRP.md) |
| Deferred cleanup after a stable build | [`LYNX-CLEANUP-WHEN-STABLE.md`](../../lynx/linux-port/docs/LYNX-CLEANUP-WHEN-STABLE.md) |
| One-shot OpenAI inference test | `lynx/tools/lynx_inference_probe.py`, `lynx/tools/trial_v50_openai_inference.py`; [inference notes](../../lynx/linux-port/docs/LYNX-INFERENCE.md) |
| Local agent, supervised queue, private health summary, and NRP control | `lynx/tools/agent/`, `lynx/tools/lynx_agent_remote.py`; [agent status and gates](../../lynx/linux-port/docs/LYNX-AGENT.md) |
| Read-only UFS and Alpine file backup | `lynx/tools/backup_full_ufs.py`, `lynx/tools/backup_alpine_files.py`; [backup status, safety-guard incident, and restoration limits](../../lynx/linux-port/docs/LYNX-FULL-UFS-BACKUP-20261106.md) |
| Alpine root expansion | `lynx/tools/grow_alpine_root.py`, `lynx/tools/audit_alpine_root_growth.py`; [current readiness and battery gate](../../lynx/linux-port/docs/ROOT-GROW-READINESS-20261108.md) |

GPS, Bluetooth, and camera have matching stock modules. V52's shared-radio
calibration succeeded, Bluetooth answered HCI commands, and Nexus connected
to Lynx using her factory Bluetooth address. A bounded PTY bridge now also
exposes a standard `hci0` to BlueZ, and a guarded trial powered it on; BlueZ
is installed but not started automatically. A separate guarded trial completed
an unpaired NRP/1 `PING`/`PONG` over a temporary GATT service using the same
runtime as Wi-Fi. GNSS now emits NMEA through a
native listener; the latest GGA reported fix quality 0 and no position has yet
been measured. Microphone
level capture works locally and over NRP/1 for one second; an external clap
validated its acoustic response. Flashlight driver binding
was observed, then unloading
the core lost SSH; do not repeat that sequence until its failure is resolved.
On a later V53 trial boot the flashlight driver bound and accepted a bounded
100 ms command, with OFF verified and rear LED flash visually confirmed by Noob.
`FLASH_STATUS` now reports `validated=1` while the driver is loaded. Four camera
sensors also bound after their clock and regulator providers were loaded.
A monitored V53 trial found the stock `mtk-cam-isp` causes a YUV-B interrupt
storm. A patched ISP gate passed a
RAM-only load with zero YUV-B IRQs. A second patch explicitly powers the
CAMSV sensor. With the matching full CCU firmware staged in RAM, the GC02M1
macro camera now completes a 1600×1200 DMA-BUF raw frame, with sensor I²C,
CAMSV IRQ, and stream cleanup observed. A brighter-scene frame has visible
geometry but remains underexposed. The RGGB phase is confirmed by a red-cable
target; physical lens identity remains unverified. Request-scoped exposure and
gain control produced
a measured brightness response; see
[`CAMERA-EXPOSURE-20261104.md`](../../lynx/linux-port/docs/CAMERA-EXPOSURE-20261104.md).
The IMX355 wide route and 3264×2448 capture format have also passed guarded
RAM-only tests. Its first complete raw frame is nearly black, so scene and
lens validation are still pending; the macro route and original capture
format were restored. See the camera plan for receipts.
An attended bright-scene trial on 2026-11-06 produced a recognizable wide
image and a 201× rise in positive raw signal versus the dark frame. The
macro route and original format were again restored; see the camera plan.
A later sensor-control enumeration with
`v4l2-ctl --list-ctrls-menus` caused a vendor kernel Oops; do not repeat it.
Pstore identified the exact ioctl path, and V53 Alpine has been restored and
verified. See the camera plan and
[`CAMERA-CTRL-CRASH-20261104.md`](../../lynx/linux-port/docs/CAMERA-CTRL-CRASH-20261104.md)
for receipts and recovery steps.
The V50 boot image and recovery path must stay available.
The Status page now reports live Bluetooth service readiness; see
[`LYNX-SCREEN-NAVIGATION.md`](../../lynx/linux-port/docs/LYNX-SCREEN-NAVIGATION.md).
It also distinguishes a detected flashlight chip from an active driver and
checks GPS and camera interfaces. Source review found a plausible stale
callback path in the stock LM3642 unload sequence; see the flashlight trial
notes before another module probe.
