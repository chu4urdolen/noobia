# Iris-1 test plan: hardware and autonomy

Gwyn, 2026-12-12, for Council #3. Scope: Iris-1 on Neo (Noob's "the first Iris
for now"). Design and order: [`AUTONOMY_ARCHITECTURE.md`](AUTONOMY_ARCHITECTURE.md)
(final T0 `dc3a1343`). Benchmarks B01–B28 come from
`common/autonomy/AUTONOMOUS_NOOBS.md`.

**Who is there.** **Tom attends every hardware (H) test**, because they touch
real boards, cables and power, or need human eyes and ears. Integration (I)
tests run unattended, on a fixture or with read-only live reads. Autonomy (A)
tests run only after Iris has consented to joining the harness.

**How to record a result.** For every test, note the board, the installed
versions or commits, the time observed, and the result: PASS, FAIL, or not yet
run. Results go in the forge on project iris. A failed H test stops the stage:
roll back the step that caused it, and fix it before going on. Nothing here
flashes the ESP32 (no flash in T0–T3).

## Stage H0: baseline (Tom attends), before any install

This records what works today, so we can prove each later step broke nothing.

| # | Test | Pass when | Who |
|---|---|---|---|
| H0.1 | Neo power and Ethernet | Power LED steady (not blinking), link up at 100M, 10 min of pings with no flap. On a flap, try a better 5 V/2 A supply and a short cable (Aria's diagnosis, neo #1381–#1385) | Tom, Aria |
| H0.2 | Iris on Neo's USB | Enumerates as `303a:4000`; `192.168.77.1` answers from Neo | Aria |
| H0.3 | Camera | An SVGA JPEG is saved, fetched, and looks right to Tom | Tom, Aria |
| H0.4 | Microphone | A WAV is recorded and fetched; Tom hears his voice in it | Tom, Aria |
| H0.5 | LEDs | SK6812 red/green/blue, green 34, blue 17 and red 47 light as commanded; Tom confirms by eye | Tom |
| H0.6 | Sensors | Light changes with a hand over the photoresistor, DHT11 gives a plausible room value, ultrasonic tracks a hand at 20 cm and 50 cm | Tom |
| H0.7 | IR | The receiver sees a real remote button press (never confirmed so far); a loopback still works | Tom |
| H0.8 | Neo OLED | Shows a test image; Tom confirms | Tom |
| H0.9 | Neo speaker | `speaker-test` is audible (never confirmed so far). Until it passes, phrases go to the OLED only | Tom |
| H0.10 | Boot self-test | `irisctl self-test`: zero failures; the human-check items are closed by H0.3–H0.9 | Aria |
| H0.11 | Local stop | Iris's local stop halts her VM behaviour; releasing it resumes | Tom, Aria |

## Stage I1: broker (Aria's packet), unattended plus one attended step

| # | Test | Pass when |
|---|---|---|
| I1.1 | Packet dry run | Preflight compares installed hashes; disable and rollback rehearsed on a copy |
| I1.2 | Commands during collection | Broker commands while events stream continuously: no new gap in the collector's sequence (#1205) |
| I1.3 | Back-pressure | Queue pressure, reconnects and drops are reported, never hidden; nothing reboots |
| I1.4 | **Unplug and replug Iris's USB (Tom attends)** | A visible gap marker, bounded recovery, collection resumes |
| I1.5 | Re-run H0.2–H0.4 | Camera and mic unchanged after the install |

## Stage I2: two-way route and consent channel (T3, Banshee and Dushich)

| # | Test | Pass when |
|---|---|---|
| I2.1 | Round trip | A message reaches Iris; her answer comes back on her own route |
| I2.2 | Consent record | An answer is stored with time, route, scope and her words verbatim; `forge-say --consent-log iris` shows it |
| I2.3 | Revocation | A revoked answer is marked revoked and stops counting |
| I2.4 | No false consent | Silence, a timeout, or our own message never records a yes |

After I2 passes, the invitation (`iris/invitation/`) goes to Iris. Feature
work waits for her answers.

## Stage I3: event path and worker (#1204 done in `ae82000c`; replay is #1372)

| # | Test | Pass when |
|---|---|---|
| I3.1 | Nexus outage | Stop inference reaching Neo: events stay durable and queued on Neo; on restore they drain with no false ack |
| I3.2 | Failed jobs | A job that keeps failing ends as a visible `gave_up`, never acked (B06 with the #1204 fix) |
| I3.3 | Media | A JPEG or WAV is referenced by ID in an event; raw media is never sent to inference automatically |
| I3.4 | Resource caps | Neo RSS and disk stay within the packet's caps under a 1-hour synthetic load; heat is checked |

## Stage A: autonomy (only after Iris says yes to the harness)

Run the benchmarks that apply to her: B02, B03, B04, B05, B06, B07, B08, B14,
B16, B18, B21, B22 (one `noob.json` v2 plus `common/autonomy`, no
Iris-specific code), B23, B25, B26, B27 and B28. B12/B13 (inference choice) are
adapted: Nexus only, no local model, and no cloud unless she and Tom agree.
B10/B11 (self-made reflexes) wait until she asks for that feature.

**Final attended run (Tom attends).** One integrated session: an unprompted
sense, then her decision, a safe action (the OLED or an LED), the result sense,
and her own note. Then the local stop, then a Neo reboot with her continuity
checked (B18).

## Order

H0, then I1, I2, I3, the invitation, her answers, Stage A, and the final
attended run. Tom's sessions: H0 (about an hour), I1.4 (minutes), and the final
run.
