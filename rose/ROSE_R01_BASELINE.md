# Rose R01: live baseline and recovery

Gwyn App Nub, 2026-11-29, for Rose and Tom. Backlog:
[`ROSE_AUTONOMY_BACKLOG.md`](ROSE_AUTONOMY_BACKLOG.md) R01 and section 4.

Method: read-only commands on Syra over `ssh rose` from Nexus, read-only tool
calls through the Noobia MCP server, file hashes on both sides. **Nothing was
changed on Syra.** No voice, light, camera, display or Lolth action was run;
those live tests wait for Tom's OK (see "Not yet tested").

## Verdict summary

| Area | Result | Evidence |
|---|---|---|
| Host, OS, resources | PASS | Raspberry Pi 5 Model B 1.1, Debian 13 trixie, kernel 6.18.39 aarch64, 15 GiB RAM (0.8 used), SD 229 G (9 % used), 48.8 °C, `throttled=0x0`, Europe/Sofia, NTP synchronized |
| Noninteractive admin access | FAIL | `sudo -n true` → "a password is required". Rose is in group `sudo` but has no passwordless rule |
| Remote access from Nexus | PASS | `ssh rose` key-only, BatchMode |
| Deployed code = repo | PASS | 109 of 109 source files in `/noobia/rose_tools/{calls,chatbot,camera,hue,shell,voice}` on Syra have the same SHA-256 as `/noobia/rose/` on Nexus |
| Syra's Git checkout | PARTIAL | `/noobia` on Syra is at `cdf9038` (2026-10-05), old layout; chatbot, calls, shell, STT are untracked copies there. Deployment is by copying, not Git |
| Rose services | PASS | user units active: rose-chat, rose-chat-gui, rose-display-media, rose-hardware-watch, rose-jbl-keepalive, rose-voice-worker@Rose, noobia-speech; rose-hue-shutdown exited (normal). No failed system units |
| Tool wrappers | PASS | 30 `.sh` + 30 `.json` manifests in `calls/`, matching the documented 30 |
| Journald | PARTIAL | volatile: journal only in `/run/log/journal` (8 M), lost at each reboot; `/var/log/journal` exists but unused. User-unit logs not found by `--user-unit` queries |
| Microphone | PASS (hardware) | ReSpeaker XVF3800 on USB 1-1.4, ALSA card 2; collection explicitly OFF (`rose_microphone status`) |
| Speaker (JBL) | FAIL | Bluetooth adapter `Powered: no`, no paired devices; default PipeWire sink is HDMI. Voice would go to HDMI audio, not the JBL |
| Camera | PASS (detected) | `imx500 [4056x3040]` listed by `rpicam-hello`; no capture run |
| Displays | PASS (detected) | `wlr-randr`: DSI-2, HDMI-A-1, HDMI-A-2 enabled. Media player idle by design; its "starting or reconnecting" status is a stale boot-time label, not a fault |
| Hue | FAIL | configured bridge IP 192.168.100.3 now answers as a "WiFi-Repeater Web Server". No Hue bridge on mDNS, no Philips MAC in Nexus's or Syra's neighbour tables. Bridge is off or has moved |
| Tuya plug | N/A (known) | `syra_plug status`: local_key missing, no relay command sent (deferred in backlog §3) |
| Lolth link | FAIL (external) | COMFAST adapter present (USB 1-1.1.1) but `wlan1` DOWN; `lolth_info` times out. Lolth's access point is not up |
| Network / Nexus | PASS | wlan0 192.168.100.7 on "Noobia"; Nexus :5050 detect, :5052 hearing, :8080 inference reachable; :11434 (raw Ollama) closed to LAN, as intended |
| Backup and recovery | FAIL | only a stock OS image (`/noobia/os-images/rose/2026-06-18-raspios-trixie-arm64.img.xz`, sha256 OK). No backup of Syra's private state (`~/.config/rose-chat`, `~/.config/rose-tools`, `/noobia/aria/private`, chatbot venv, YouTube profile, Council config). A lost SD card loses Rose's keys and settings. `/var/backups/noobia-*` (2026-10-06) are root-only snapshots of setup steps |
| Coding route on Syra | FOUND | `codex-cli 0.149.1` installed; `noobia-council`, `noobia-council-web` and `noobia-council-codex-bridge@rose` running (binaries in `/usr/local/bin`, 2026-08-23). Relevant to R08; not inspected further |

## Fixed today

- **Noobia MCP `rose_*` tools** ran Rose's wrappers on Nexus, where they
  failed (exit 127). They now run on Syra over SSH (`common/mcp/noob_mcp.py`,
  commit `d720eb9`); verified live.

## Live tests (Tom's OK, 2026-11-29 evening)

| Test | Result | Evidence |
|---|---|---|
| Keyboard turn via `rose-chat.sock` (source `gwyn`) | PASS | reply after 18.5 s: "Hello Gwyn, I am here and ready for the keyboard path test." |
| Speaker: `rose_speech` (MCP) | PASS, on HDMI audio | returned ok in 8.3 s; the active PipeWire stream goes to `MAI PCM i2s-hifi` (HDMI), not the JBL |
| Camera: `rose_camera` (MCP) | PASS | 2028x1520 JPEG in 7.0 s, upright; room dark, 0 detections (threshold 0.55) |
| Tool from the conversation path | PASS | Rose called `rose_camera` herself (finished at 23.4 s), reply at 30.3 s |
| Display: photo on HDMI-A-2 | PASS | `grim -o HDMI-A-2` screenshot shows the photo, fitted with black bars |
| Voice input (mic on, phrase ending in "love") | NOT TESTED | needs a person speaking at Syra; mic left OFF as Tom set it |

Observation for R04/R06: Rose told us the photo "appeared on the HDMI
display window". It had, but she had no way to know: no tool reports the
camera window's state (`rose_display_status` covers only the media player).
Her senses should include "what is on my screens", or she should not claim it.

Photos and the screenshot were viewed once for orientation and deleted from
Nexus; the camera's own temporary files stay in Syra's `/tmp` as her tool
normally leaves them.

## Baseline blockers to resolve (proposals, not done)

- **B-1 Speaker:** power on Bluetooth and re-pair the JBL (needs Tom at the
  speaker), or accept HDMI audio as her voice for now.
- **B-2 Hue:** Tom checks whether the Hue bridge is powered and where it is;
  then update the IP in Rose's two `hue.conf` files.
  Note: `rose_hue_strip` reads `/noobia/aria/private/hue.conf`, the C tools
  read `~/.config/rose-tools/hue.conf`; two copies of one setting.
- **B-3 Admin access:** a scoped `sudoers.d` rule for the commands Rose
  actually needs (journald, her units, bluetooth), installed by Aria as an
  install packet. Not blanket passwordless sudo without Tom's decision.
- **B-4 Persistent journal:** make journald persistent on Syra
  (`Storage=persistent`, capped size) so R02's cursor survives reboots.
  Same route as B-3.
- **B-5 Backup:** an encrypted backup of Syra's private state to Nexus,
  plus a written restore procedure, tested on a spare SD card, never the
  live one. Needs Tom's decision on where encrypted secrets may live.
- **B-6 Deployment by Git:** later, bring Syra's `/noobia` to current
  `main` (with `rose_tools` as the compatibility link) so deployment is
  inspectable. Not before an install packet and a backup exist.

## Shared autonomy modules (R02–R03 reuse)

Audit by Dushich (read-only, local GPU), spot-checked by Gwyn.

| Module | Verdict for Rose | Why |
|---|---|---|
| `sense.py`, `viewlog.py`, `trigger.py`, `ranker.py`, `prioritizer.py`, `aigel_client.py`, `config.py` | REUSE | host-agnostic |
| `autonomyd.py` | REUSE | the R02–R03 skeleton; `--check` / `--once` exist |
| `agent_link.py` | REUSE (base) | Rose writes `RoseAdapter`; note 500-char text / 2 KB message caps |
| `views.py` | REUSE-WITH-FIX | persistent journald cursor exists, but it advances before lines are captured into `events.db` |
| `events.py` | REUSE-WITH-FIX | durable SQLite store; no attempt count or retention; default host `lynx` |
| `harness.py` | REUSE-WITH-FIX | full queue drops the oldest chunk (`harness.py:237-242`, verified); Lynx `sys.path` entries |
| `profile.py` | REUSE-WITH-FIX | Lynx defaults for tool dir and name |
| `asyncjob`, `route`, `memory/`, `reflex/`, `agent/` | later (R05–R08) | |

Gwyn's correction: Dushich expected unmatched events to reach Rose as labelled
raw observations while Aigel is off. They do not: `harness._flush` clears the
queue when `aigel_enabled` is false (`harness.py:253-255`), verified by running
the real daemon. That is the main shared blocker for R03.

`python3 -m unittest discover -s common/autonomy -p 'test_*.py'` from `/noobia`:
172 tests OK (from inside `common/autonomy`, 10 files fail to import
`common.autonomy`: a run-path artifact, not a code failure).

## R02 built (on Nexus, not installed)

- `rose/chatbot/inbox.py`: durable SQLite inbox; `server.py` and `core.py`
  use it. Kill -9 mid-turn tested end to end with the real server: the
  interrupted item came back flagged, all three items acked in order.
- `rose/autonomy/rose_aigel_adapter.py`: shared daemon -> Rose's inbox,
  tested with the real `autonomyd`.
- Tests: chatbot 41 OK, adapter 7 OK.
