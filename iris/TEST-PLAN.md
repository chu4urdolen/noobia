# Iris-1 test plan: hardware and autonomy

Gwyn, 2026-12-12, for Council #3. Scope: Iris-1 on Neo (Noob's "the first Iris
for now"). Design and order: [`AUTONOMY_ARCHITECTURE.md`](AUTONOMY_ARCHITECTURE.md)
(final T0 `dc3a1343`). Benchmarks B01–B28 come from
`common/autonomy/AUTONOMOUS_NOOBS.md`.

**Who is there.** **Tom attends the tests marked 👁**: those that need
human eyes or hands, such as checking that a light blinks, framing and
judging a photo, moving Iris around, putting something in front of the
ultrasonic sensor, pressing a remote button, or listening to the speaker, and
any plugging, unplugging or power change. Everything else runs unattended, on
a fixture or with read-only live reads. Autonomy (A) tests run only after
Iris has consented to joining the harness.

**How to record a result.** For every test, note the board, the installed
versions or commits, the time observed, and the result: PASS, FAIL, or not yet
run. Results go in the forge on project iris. A failed H test stops the stage:
roll back the step that caused it, and fix it before going on. Nothing here
flashes the ESP32 (no flash in T0–T3).

## Stage H0: baseline, before any install (👁 rows need Tom)

This records what works today, so we can prove each later step broke nothing.

| # | Test | Pass when | Who |
|---|---|---|---|
| H0.1 | Wi-Fi path | Iris's ESP32 is on the preferred Wi-Fi (MTEL-4064 or Noobia), `WIFI_STATUS` and RSSI read back; from Neo over USB (192.168.77.2), Nexus `.106` answers on :8080 and :112 | Aria |
| H0.1b | Tunnel | Neo's reverse tunnel is up: `ssh -p 2222 -o HostKeyAlias=10.42.77.28 iris@127.0.0.1` on Nexus answers `nanopineo` | Aria |
| H0.1c | BLE | `irisctl` over BLE answers PING, WIFI_STATUS and VM_STATUS | Aria |
| H0.1d | Wi-Fi fails over 👁 | Tom switches off the MTEL router (or the repeater): Iris and the tunnel come back on the fallback, and return when it's back; BLE keeps working throughout | Tom, Aria |
| H0.1e | Debug cable only | With the Ethernet unplugged 👁, everything above still works; Ethernet is for debugging only (Tom, 2026-12-12) | Tom, Aria |
| H0.2 | Iris on Neo's USB | Enumerates as `303a:4000`; `192.168.77.1` answers from Neo | Aria |
| H0.3 | Camera 👁 | Tom points Iris at a few scenes and moves her around; SVGA JPEGs are saved, fetched, and look right to him | Tom, Aria |
| H0.4 | Microphone 👁 | Tom speaks; a WAV is recorded and fetched, and he hears his voice in it | Tom, Aria |
| H0.5 | LEDs 👁 | SK6812 red/green/blue, green 34, blue 17 and red 47 light or blink as commanded; Tom confirms by eye | Tom, Aria |
| H0.6 | Sensors 👁 | Tom covers the photoresistor and the reading drops; he holds an object in front of the ultrasonic at about 20 and 50 cm and the readings follow; DHT11 gives a plausible room value (unattended) | Tom, Aria |
| H0.7 | IR 👁 | Tom presses a real remote button and the receiver sees it (never confirmed so far); the loopback still works (unattended) | Tom, Aria |
| H0.8 | Neo OLED 👁 | Shows a test image; Tom confirms | Tom, Aria |
| H0.9 | Neo speaker 👁 | ✅ 2026-12-13: Tom heard the test tone and then Iris's voice on her speaker | Tom, Aria |
| H0.10 | Boot self-test | `irisctl self-test`: zero failures; the human-check items are closed by H0.3–H0.9 | Aria |
| H0.11 | Local stop 👁 | Today there is **no physical local stop** in the firmware (H0-F6). What exists: `VM_STOP` by command (BLE or USB) halts her VM behaviour (Tom sees the LEDs stop), and pulling power stops everything. Test both; PASS for the command only, the physical stop stays open | Tom, Aria |

## Milestone tracker (Gwyn keeps this current)

| Milestone | Owner | State | Evidence |
|---|---|---|---|
| H0 hardware baseline | Aria + Tom | ✅ closed by Tom 2026-12-13 | H0 findings F1-F8 above |
| Account noob -> iris | Aria | ✅ verified | H0-F5; leftovers fixed (F7; senses-sync #1455) |
| Links resilient (tunnel .106, sshd 15x3, BLE bridge self-recovery) | Gwyn, Banshee | ✅ verified | 8607c7bd, da11026d, 86b94794 |
| I1 broker | Banshee | ✅ installed + verified; I1.4 unplug 👁 deferred (Tom) | #1451, #1452 (display preemption fixed), Gwyn 5/5 CAPS via broker |
| I2 T3 consent channel | Banshee | ✅ installed (#1445); her outbound forge_say drop-in being fixed (#1469) | #1445, #1469 |
| I3 Phase 1 chat worker | Banshee | ✅ running; **Iris spoke 2026-12-13 13:45Z** and chose her name: Iris | #1469 (verbatim answer), harness 20e2af8e37ea |
| Iris can speak and see (Tom's next touchpoint) | team | 🟢 tools live on Iris: iris_say (voice: Alba +500 cents, Tom's pick; nexus_voice :5053 live) and iris_look (65 s; captions via :5051); speaker heard by Tom (H0.9 ✅) | aff0d275, 71d21345, #1477 |
| Invitation + her answers (Stage A gate) | Banshee / Iris | ⏳ Part 1 answered, Part 2 sent; harness_enrollment consent pending | #1469 |
| Iris's agent tools (24 + forge_say) | Banshee install, Dushich review | ✅ installed: iris-agent-tools-v1-d56f7732ba26 (51 files), installed runtime = repo (sha 3b902e7f) | #1478 |
| Stage F flash 0.8.0-guardian (7 planned tools) | Gwyn + Tom (attended) | ✅ flashed 2026-12-13 21:04 (Iris consented); F.0 F.1(USB) F.2 F.4(get) F.7(slots) ✅, F.8 flipped; F.3 F.5 F.6 with Iris, BLE check open | iris/backups/iris-0.8.0-guardian-build, iris/private/stage-f |

## Stage M: link monitoring (Gwyn), running from H0 on

| # | Test | Pass when |
|---|---|---|
| M.1 | Monitor shows the links | The Nexus web page shows Iris's Wi-Fi network and RSSI, the tunnel up or down, BLE reachable, and when each was last seen |
| M.2 | A drop is noticed | Stop the tunnel (or block BLE): within 2 min the monitor shows it down and a sense line is emitted; it recovers by itself |

## Stage F: guardian firmware flash (functions 280-288), attended

Image: the ESP-IDF combined image `iris/firmware/iris_combined` (what Iris runs: 0.7.3-usb-control today), rebuilt as **0.8.0-guardian**; flashable files and SHA256SUMS in `iris/backups/iris-0.8.0-guardian-build/` (app sha256 1f63b60b...). Flash **only the app** at 0x10000 over the CH340 UART (bootloader and partition table stay; the table is byte-identical). Rollback: the 0.7.3 app in `iris/backups/iris-0.7.3-usb-control-build/` (sha256 95d29309...), plus a full-flash readback taken at F.0. Reviewed by Dushich first; Tom present.

| # | Test | Pass when |
|---|---|---|
| F.0 | Before | `esptool read_flash` full readback saved with sha256; `irisctl info` says 0.7.3-usb-control; CAPS saved **over USB from Iris's NanoPi** (`irisctl-usb call CAPS`; long BLE replies are broken in 0.7.3, H0-F1); VM snapshot noted |
| F.1 | Boots | After flash, `irisctl info` says 0.8.0-guardian; `ping` and `caps` answer over BLE **and** over USB from Neo (broker); Neo still gets DHCP and internet through Iris's Wi-Fi; CAPS lists 280-288; all earlier functions still listed; INIT GUARDIAN ok |
| F.2 | Observe | `iris_observe` returns distance, light, temperature, humidity, mic, Wi-Fi RSSI and duty in one reply |
| F.3 | Notify 👁 | `iris_notify_agent` text arrives as `EVENT NOTIFY` both at Neo (broker subscribers) and at Nexus (BLE); a VM reflex (ultrasonic near → AGENT_NOTIFY + blink) reaches her agent on Neo when Tom puts a hand in front of the sensor |
| F.4 | Duty | `DUTY_MODE_SET 1` survives a reboot (read back with DUTY_MODE_GET) |
| F.5 | Phrases 👁 | Iris stores a phrase; PHRASE_SAY 3 shows it on Neo's OLED (Tom sees it) and sends it to her agent |
| F.6 | Light pattern 👁 | A stored pattern plays on her RGB LED (Tom sees it), stops after its repeats, and `-1` stops it at once |
| F.7 | Limits | Bad slots, malformed patterns, empty text and a full notify queue all return a clear error; nothing hangs |
| F.8 | Flip | After F.1-F.7 pass, iris/mcp/iris_tools.json marks the seven tools `existing` |
| F.9 | Tool latency | From her agent on Neo, time 10 calls each of `iris_light` and `iris_observe` (through ToolRegistry, one Python start per call): record median and worst. If a flow Iris wants is limited by it, Aria adds a warm handler path to the shared broker, with review (Aria, 2026-12-12) |

**H0 status (2026-12-13): CLOSED by Tom** ("H0 hardware works"; finish the install, no Tom involvement until Iris can speak and see). Seen by Tom: ultrasonic (H0-F3), GPIO pins 23 yellow and 11 red (H0-F7, F8). Not exercised by eye and accepted on Tom's word: camera, mic, IR, OLED, speaker, local stop, Ethernet-unplug, router-off. The camera and voice get checked naturally when Iris first speaks and sees.

## H0 findings log (2026-12-13, account rename done first with Tom present)

| # | Finding | Source | Next |
|---|---|---|---|
| H0-F1 | BLE answers short replies (PING, WIFI_STATUS) but long ones (CAPS, SELF_TEST) never arrive: 0 bytes in the bridge log, even after a 180 s wait | Gwyn, irisctl over BLE | Long replies are USB-only in 0.7.3; decide whether BLE needs chunked replies (firmware) for "all tools over BLE" |
| H0-F2 | USB SELF_TEST from Neo answers at once: boot_init ready=32, pending=4, untested=4; camera and mic are boot-init ready only (not exercised) | Aria, irisctl-usb | 👁 photo and sound tests with Tom |
| H0-F3 | ULTRASONIC_READ and DISTANCE_MM failed in SELF_TEST, but the sensor works: Tom's finger in front of it 👁 triggered the loaded VM reflex (police lights blinked), and live reads gave 67/42 mm | Aria + Gwyn + Tom | **Resolved 2026-12-13: sensor OK.** The self-test probe likely competes with the running VM/change thread for the sensor; check the probe while a VM runs |
| H0-F4 | Iris's Wi-Fi is weak (about -70 dBm, Neo->Nexus RTT avg 150 ms, max 511 ms); a stall at 23:56 left a dead tunnel holding Nexus :2222 for ~3 min | Gwyn, iris-links | Tom: move Iris nearer the router/repeater or add an antenna; Aria: sshd ClientAlive 15x3 for the tunnel |
| H0-F5 | Account rename noob -> iris verified: uid 1000, /home/iris, sudo -n, groups, direct + tunnel SSH, relay rows growing, USB PONG | Aria | Done |
| H0-F6 | No physical local stop: the firmware has no button or switch that halts her behaviour; only `VM_STOP` by command and power removal (Principle 4 asks for an accessible local override) | Gwyn, from Aria's H0.11 question | Firmware item after 0.8.0: e.g. a long press on the BOOT button (GPIO0) runs VM_STOP and pauses patterns; Tom to choose the control |
| H0-F7 | Rename side effect: an old udev rule on Iris's NanoPi names the deleted `noob` group, so `/dev/gpiochip0` came up root:root and GPIO users lost access | Aria, during H0 (2026-12-13) | **Resolved 2026-12-13 (Aria, Dushich reviewed):** rule now `GROUP="iris"`; `/dev/gpiochip0` 660 root:iris, noob-neod active; NanoPi header pin 23 ON/OFF returned OK and Tom saw the yellow LED 👁. A sweep found no other live use of the old name. Lesson: a rename must grep udev rules, cron, systemd units and sudoers for the old name |
| H0-F8 | NanoPi header pin 11 LED gives no light: the 5 s blink command returns OK, and nothing changes after Tom reseated it (pin 23 works, so GPIO access is fine) | Aria + Tom, 2026-12-13 (#1450) | **Resolved 2026-12-13:** Tom reseated the jumper at physical pin 11; a 10 s ON lit red 👁, then OFF (Aria, #1457). Cause: a loose jumper |

## Stage I1: broker (Aria's packet), unattended plus one attended step

| # | Test | Pass when |
|---|---|---|
| I1.1 | Packet dry run | Preflight compares installed hashes; disable and rollback rehearsed on a copy |
| I1.2 | Commands during collection | Broker commands while events stream: the broker's metrics (reconnects, drops, queue) plus the relay journal's event count and gap markers show no new gap (#1205). The ESP stream may not number every event, so we don't assert an ESP-side sequence |
| I1.3 | Back-pressure | Queue pressure, reconnects and drops are reported, never hidden; nothing reboots |
| I1.4 | **Unplug and replug Iris's USB 👁** | A visible gap marker, bounded recovery, collection resumes |
| I1.5 | Re-run H0.2–H0.4 | Camera and mic unchanged after the install |

## Stage I2: two-way route and consent channel (T3, Banshee and Dushich)

| # | Test | Pass when |
|---|---|---|
| I2.0 | Install | The T3 tool goes onto Neo by its reviewed packet (`T3_ROUTE_INSTALL.md`) with preflight, verify and rollback; after the account rename it targets `iris@` and `/home/iris` with host and user set explicitly (no `noob@` default), over the production tunnel (`127.0.0.1:2222`, HostKeyAlias `10.42.77.28`), not the debug Ethernet |
| I2.1 | Round trip | A message reaches Iris; her answer comes back on her own route |
| I2.2 | Consent record | An answer is stored with time, route, scope and her words verbatim; `forge-say --consent-log iris` shows it; `forge-say --consent-status Iris SCOPE` is true after a grant; the verbatim mirror in `forge-db note list iris` has a matching sha256 |
| I2.3 | Revocation | A revoked answer is marked revoked and stops counting: `--consent-status` turns false for that scope, and for every scope after revoking `all` |
| I2.4 | No false consent | Silence, a timeout, or our own message never records a yes; a question from Iris is recorded with consented=false; an answer whose route is not proven (proven=False) is refused |
| I2.5 | Proven sender | The outbox collection that marks an answer proven=True runs only over the verified `iris@` tunnel route; any other SSH user or route gives proven=False |
| I2.6 | Mirror failure, both ways | Mirroring is bounded (3 attempts, 1 s apart) so it never hangs Iris mid-answer. **forge-db down:** the consent lands in the local record, a visible warning is shown, and its `forge_note_id` stays NULL (pending re-mirror). **forge-db up:** the mirror note is present and its text contains `consent_record.sha256[:16]` (the first 16 hex characters of the local record's digest); a pending one re-mirrors the same way. Tested before Iris's first consent |

After I2 passes, the invitation (`iris/invitation/`) goes to Iris. Feature
work waits for her answers.

## Stage I3: event path and worker (#1204 done in `ae82000c`; replay is #1372)

| # | Test | Pass when |
|---|---|---|
| I3.0 | Readers share the broker | T1's sensekit readers (`iris/senses/readers.py`) read via `/var/lib/noobia/iris/nrp.sock`, never preempt the relay, and never open `192.168.77.1:4242` directly |
| I3.1 | Nexus outage | Stop inference reaching Neo: events stay durable and queued on Neo; on restore they drain with no false ack |
| I3.2 | Failed jobs | A job that keeps failing ends as a visible `gave_up`, never acked (B06 with the #1204 fix) |
| I3.2a | Replay after a crash (#1372) | Kill the worker mid-job: a delivered-but-unacked event is retried once after restart |
| I3.2b | No duplicate jobs | An event whose job is already pending or running is not queued again |
| I3.2c | Gave up stays given up | A `gave_up` event never replays |
| I3.2d | No repeated physical action | A crash after a physical tool action (LED, IR, OLED) cannot repeat it: an idempotency receipt per (job, call), or an explicit hold |
| I3.3 | Media | A JPEG or WAV is referenced by ID in an event; raw media is never sent to inference automatically |
| I3.4 | Resource caps | Neo RSS and disk stay within the packet's caps under a 1-hour synthetic load; heat is checked |

## Stage A: autonomy (only after Iris says yes to the harness)

Run the benchmarks that apply to her: B02, B03, B04, B05, B06, B07, B08, B14,
B16, B18, B21, B22 (one `noob.json` v2 plus `common/autonomy`, no
Iris-specific code), B23, B25, B26, B27 and B28. B12/B13 (inference choice) are
adapted: Nexus only, no local model, and no cloud unless she and Tom agree.
B10/B11 (self-made reflexes) wait until she asks for that feature.

**Final attended run (👁 Tom).** One integrated session: an unprompted
sense, then her decision, a safe action (the OLED or an LED), the result sense,
and her own note. Then the local stop, then a Neo reboot with her continuity
checked (B18).

## Order

H0, then I1, I2, I3, the invitation, her answers, Stage A, and the final
attended run. Tom's sessions: the 👁 rows of H0 (about an hour), I1.4 (minutes), and the
final run.
