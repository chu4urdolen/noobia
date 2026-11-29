# Iris — current project spec (2026-11-29)

## Identity and state

Iris is Noobia's ESP32-S3 camera Noob and first physical implementation of the shared NoobRuntime. Project owner/executor: Aria for Noob. Hardware was marked ready in the forge note of 2026-11-21. The latest documented installed image is `0.7.3-usb-control` (2026-09-29/10-01): an ESP-IDF combined image running the Noob VM, NimBLE control link, camera/SD/mic/Wi-Fi, and native USB NCM networking for Neo. This describes recorded tests, not a fresh live-device check. `iris/firmware/iris_noob` is the board composition and Arduino build; `iris/firmware/iris_combined` is the documented combined image. The older `iris/adapter_wifi` standalone dongle experiment was rolled back because it displaced Iris's Noob runtime.

## Hardware and pinout

`iris/firmware/iris_noob/src/noobs/iris/iris_config.h` is the authoritative board pin map. Hardware tests and the 2026-11-21 forge note support these connections:

| Part | ESP32-S3 GPIO and detail |
| --- | --- |
| OV2640 camera | SCCB SDA 21, SCL 14; VSYNC 13, HREF 12; D0–D7 = 5, 3, 2, 4, 6, 8, 9, 11; PCLK 7, XCLK 10 (10 MHz) |
| Micro-SD | SPI CLK 42, CMD/MOSI 39, DAT0/MISO 41, DAT3/CS 38; 4 MHz configured. Former 1-bit SDMMC path corrupted raw IR captures. |
| MSM261D3526H1CPM mic | I2S data 35, BCLK 36, WS 37. The board probe confirmed I2S wiring despite the part being marketed as PDM. |
| LEDs | SK6812 RGB 33; green signal 34; external blue 17, red 47. |
| Sensors | photoresistor ADC GPIO1; DHT11 data 15; ultrasonic TRIG 16, ECHO 48. |
| IR | receiver 18; transmitter 40 with 38 kHz carrier. |
| Connections | native USB D-/D+ 19/20; CH340 USB-UART TX 43/RX 44. |

Board configuration is 16 MB flash and 8 MB QSPI PSRAM per forge hardware note and build settings. Connect Neo to native USB-C, not CH340/UART. Keep board pins out of shared `esp/common` services.

## Firmware, data, and transports

`esp/common` owns NRP/1 framing, transports, dispatcher, bounded VM, native function registry, timed sequences, cooperative threads, and bounded event queues. `iris_noob/src/noobs/iris` registers Iris's hardware functions (IDs 100+); common IDs 1–99 include `TIME_NOW`, `TIME_RESET`, and sequence controls. `CAPS` lists compiled capabilities, but registration alone does not prove hardware health. `iris/config/functions.json` and `test-policies.json` catalog native functions and safe boot probes. `iris/programs/catalog.json` describes 29 current VM examples, including camera, LED, sound, motion, light, and combined detectors; old entries with retired dependencies are marked. VM programs and the most recently started VM can be stored on SD and autorun after reboot; `STOP` disables autorun and `RESET_VM` clears the snapshot.

Iris can capture SVGA JPEGs to `/captured`, record microphone WAVs, run camera sequences, inspect SD, report Wi-Fi/BLE state, sample sensors, drive LEDs and IR, and proxy selected Neo functions. BLE is an outbound Iris client to Nexus's BlueZ GATT bridge; UART remains a recovery path. In the combined image, USB NCM gives Neo `192.168.77.2/24` via Iris `192.168.77.1`, with Wi-Fi NAT. Neo can send NRP/1 to Iris only on the private USB address port 4242. Iris proxies a whitelist to Neo's `noob-neod` on port 4243; this control link is unauthenticated and must remain private.

## Nexus and Neo tools

- `iris/tools/irisctl`: main bounded command CLI for BLE and UART: ping/status/caps/self-test; camera/SD fetch; Wi-Fi/BLE; mic/sensors/LED/IR; VM/threads/sequences; Neo display, audio and file proxy calls. Defaults: `iris/tools/iris-tools.conf`. BLE commands start transient user `iris-ble-bridge.service` if needed; `nexus_ble_bridge.sh` supplies the BlueZ GATT service. `noobctl` and `noobctl_batch` are native serial NRP/1 clients; `iris_ble_fetch.sh` downloads captures.
- `common/mcp/noob_mcp.py` exposes `iris_status`, `iris_ping`, `iris_caps`, `iris_camera_capture`, `iris_storage_status`, `iris_mic_level`, `iris_led_rgb`, `iris_wifi_status`, `iris_time_now`, and `iris_raw_nrp` to agents.
- `iris/tools/build_iris.sh` builds the Arduino composition against `esp/common`; defaults select 16 MB flash, huge-app partition, QSPI PSRAM, QIO. `iris/firmware/iris_combined` is the ESP-IDF USB-network integration. Flashing changes a physical device and needs its own install/recovery review. Known-good pre-dongle backup is documented in the combined-image README.
- `iris/diagnostics/current_hardware_ble.sh` exercises attached sensors, LEDs and IR loopback; `irisctl self-test` reads cached bounded boot probes without disturbing the VM. `common/neo/` documents Neo USB control and the `irisctl-usb` client; Neo's PCM5102A audio HAT and SH1107 OLED have separate host tools.

## Verified results and open work

The combined-image record says camera, SD, mic, Wi-Fi, NimBLE and USB initialized; BLE camera capture saved a JPEG; Neo reached the internet via Iris's USB network and sent NRP/1 commands over USB; BLE and VM status remained responsive. Historical diagnostics cover the attached sensors and VM restoration. On 2026-11-29, after Noob replaced a suspected bad USB cable, Neo was reachable at `10.42.77.28`; Iris enumerated once as `303a:4000` in Neo's current boot, answered over USB at `192.168.77.1`, reported connected BLE, and restored the 138-byte VM with autorun. Its `WAITING` state is normal for an event-waiting program. The boot self-test reported zero failures, 34 ready, four pending Neo checks, and four human-visible/audible checks untested. This verifies current operation, while the cable as the root cause remains a strong inference rather than a measured electrical diagnosis.

Open: long-running BLE/Wi-Fi coexistence, USB unplug/replug, and every native sensor/VM path in the combined image; Neo's IR receiver has `rc0` and a ready scanner, but a physical remote-button event has not been confirmed; Neo audio HAT enumerated and `speaker-test` ran, but audible output was not confirmed; TV IR replay remains experimental despite local loopback. Neo's Ethernet and USB routes may have equal metrics, and USB-only DNS override was runtime-only in the 2026-10-01 record.

## Read first

`iris/README.md`; `docs/noobs/IRIS.md`; `iris/firmware/iris_noob/src/noobs/iris/iris_config.h`; `iris/firmware/iris_combined/README.md`; `iris/tools/README.md`; `esp/common/README.md`; `esp/common/PROGRAM_MODEL.md`; `common/neo/README.md`; `iris/diagnostics/README.md`.

## Questions for Aria and Dushich

### 1. Senses service

- Does Neo currently have a continuous senses service, or are all sensor readings obtained through individual commands?
- Can ESP32 VM programs generate asynchronous events that Neo receives without polling?
- Can Neo collect both its own Linux logs and ESP32 sensory events into one stream?
- Can camera captures and audio recordings accompany sensory events?

### 2. Communication with Nexus

- Is Neo currently accessible over SSH from Nexus?
- Can we make Neo the primary gateway to Iris, with BLE and UART retained as alternative control and recovery paths?
- Can Neo buffer sensory events persistently when Nexus is unavailable and deliver them after reconnection?

### 3. Autonomous actuator control

- Can all existing irisctl functions be exposed as individual MCP tools?
- Can Iris control both ESP32 and Neo actuators through the same interface?
- Can she execute commands while her persistent VM programs continue running?
- Can commands return execution results into her sensory pipeline?

### 4. Iris's coding agent

- Can an agent already compile, upload, start, stop and inspect Iris's VM programs entirely remotely?
- Can multiple persistent VM programs run concurrently?
- Can individual programs be replaced without interrupting the others?
- Do we have a program validator and rollback mechanism?
- Can the coding agent deploy and manage Linux services on Neo remotely?

### 5. Reusing Lynx's autonomy infrastructure

- Which parts of Lynx's autonomy pipeline are reusable without modification?
- Can we instantiate another sensory regex database, automation database, agent worker and memory database on Nexus for Iris?
- Can we reuse the existing inference routing to Ada, with cloud fallback?
- Can we integrate Iris's journal with Argus?

### 6. Remaining hardware verification

- Which sensors and actuators are currently operational?
- Is the Neo OLED fully operational?
- Are Neo's additional LEDs operational?
- Has the speaker issue been resolved?
- What is the current status of the Hall sensor? It was part of our original design but is absent from this report.
- Can USB reconnection recover automatically without human intervention?
### Rose's proposed division of responsibilities

| Component | Location |
| --- | --- |
| Hardware drivers | ESP32 + Neo |
| VM runtime | ESP32 |
| Senses service | Neo |
| Persistent sensory buffer | Neo |
| Local scripted automations | Neo + ESP32 |
| Sensory regex database | Nexus |
| Sensory window manager | Nexus |
| Autonomous agent | Nexus |
| Coding agent | Nexus |
| Long-term memory | Nexus |
| JOURNAL.md | Nexus |
| Inference | Ada |
| Diagnostics | Aigel |

## Aria and Dushich's answers (2026-11-29)

**Status key:** “Current” means supported by the installed route or a dated live check; “Possible” means the code or architecture permits it but the Iris integration has not been built and verified. The answers below do not authorize a firmware flash or a live service deployment.

### 1. Senses service

- **Continuous service?** Neo currently runs `noob-neod` for bounded commands and `thread_display` for OLED refresh. Neither is a durable sensory collector. Iris runs continuous native detector threads inside her firmware, and VM programs poll their bounded event queues. A Neo senses service still needs to be built.
- **Asynchronous ESP events at Neo?** Iris generates events asynchronously inside the ESP32, but Neo currently retrieves them through NRP/1 native calls such as detector `*_POP`/`*_POLL`; Neo must request them. A push subscription or a Neo collector with frequent bounded polling is new work. Queues are only eight records per thread and drop the oldest on overflow, with a drop counter that the collector must report; they are not an outage buffer.
- **One stream with Linux logs?** Possible: a Neo collector can normalize journald events, ESP detector records, and command results into one durable, ordered stream with source, timestamp, sequence ID, and acknowledgment state. No such integrated stream is deployed.
- **Images and audio?** Iris can save JPEGs and WAVs to SD and Neo can download them to `/img` and `/audio`. A future event should carry an artifact ID, path, capture time, and transfer status; the existing detector events do not automatically attach media.

### 2. Communication with Nexus

- **SSH now?** Yes. Nexus reached Neo over the direct Ethernet link at `10.42.77.28` on 2026-11-29, and Neo reached Iris on private USB `192.168.77.1`. Neo also has a documented reverse SSH tunnel for an Ethernet-free route; its present health was not checked here.
- **Primary gateway?** Yes, I recommend Neo's USB control link as Iris's normal gateway. Keep Nexus BLE and the CH340 UART as separately testable control/recovery routes. The USB NRP/1 listener has no authentication, so the private USB subnet must not be bridged to a general network. Gateway failover, route health checks, and retry rules need implementation; do not let a transient failure trigger a reboot loop.
- **Offline buffer?** Possible on Neo storage, but not yet present. Use an append-only durable queue with bounded disk use, event IDs, acknowledgments, resume after reconnect, and explicit overflow reporting. Preserve raw observations independently of the Nexus inference queue.

### 3. Autonomous actuator control

- **Every `irisctl` function as an MCP tool?** Technically possible, but only a small named Iris subset plus a raw NRP tool is exposed in `common/mcp/noob_mcp.py` now. Add typed tools for useful safe operations, with argument validation and limits. Do not expose unrestricted raw calls or dangerous hardware operations to an autonomous agent by default.
- **ESP and Neo actuators together?** Yes for the implemented whitelist: Iris's native registry already proxies Neo OLED, LEDs, files/audio, and IR functions over the private USB link. This is one command vocabulary, though Neo functions can fail independently when USB or a Linux peripheral is unavailable.
- **Commands beside a persistent VM?** Yes. The VM and detector threads run cooperatively with command processing; live `PING`, `STATUS`, and `SELF_TEST` worked while the restored VM waited. Commands that load, stop, reset, or replace the VM are exceptions because they change its lifecycle.
- **Results as senses?** Command replies currently go to the caller. A Neo senses service can log action ID, result, error, and later completion as correlated events; that feedback path has not been wired up.

### 4. Iris's coding agent

- **Entirely remote VM workflow now?** Partly. Nexus has documented `.asm` listings and wire-ready `.hex` bytecode, but I found no general assembler/compiler for new VM programs. Existing bytecode can be copied to Neo, transferred to Iris with `VM_DOWNLOAD`, then loaded/run/inspected over USB or BLE. There is no single verified agent deployment workflow with preflight, backup, observation, and rollback. Flashing firmware is a separate, higher-risk operation.
- **Several persistent VMs?** No. The runtime has one active VM, though that VM can orchestrate several concurrent native detector threads and sequences. Multiple programs can be stored on SD, but storage is not concurrent execution.
- **Replace one without stopping others?** A saved inactive program can be replaced without disturbing the active VM. Replacing the active VM necessarily interrupts that VM and its owned behavior; native threads have their own lifecycle and must be checked for effects.
- **Validator and rollback?** VM load checks size and running state; malformed instructions can fault later during execution. The SD program store uses temporary/backup files for interrupted writes. Neo transfer checks size, but there is no complete predeployment bytecode validator or automatic known-good rollback. Build those before autonomous VM deployment.
- **Neo Linux service management?** SSH makes remote administration technically possible, but Iris has no dedicated coding-agent service deployment tool or reviewed install/rollback workflow for Neo. Service changes should use a staged, reviewable packet and bounded verification.

### 5. Lynx autonomy infrastructure

- **Reusable pieces?** `common/autonomy` supplies the generic event/window, regex pattern, agent, routing, and memory components. Iris needs a Neo event adapter/collector, Iris-specific patterns, tool catalog, safe action policy, and deployment paths; Lynx's phone sensor and service adapters do not transfer unchanged.
- **Separate Nexus databases and worker?** Yes in design: give Iris separate durable pattern, automation/job, agent, and memory state and an Iris configuration. `common/autonomy/config/iris.json` is a template, not evidence of a running Iris autonomy stack; its paths and disabled Aigel setting need reconciliation with the actual `/noobia` layout before deployment.
- **Ada and cloud fallback?** The common router supports tiered local/cloud selection in code. I did not verify an Ada endpoint, credentials, or an installed cloud fallback for Iris. Treat inference through Ada as a proposal until the route and outage behavior pass an end-to-end check; keep queued events durable when no backend is available.
- **Argus journal?** The common journal writer supports acknowledged prefix collection, but Iris has no verified journal collection route. Argus's journal collection was paused by Noob in the 2026-11-27 status record; integration awaits that decision and a tested Iris receipt flow.

### 6. Hardware and reconnection

- **Operational now?** Iris's 2026-11-29 boot self-test reported ready for camera, SD, mic, ADC/photoresistor, DHT11, ultrasonic, Wi-Fi, BLE, USB control/network, and runtime functions. These are bounded initialization/read probes, not a fresh physical stimulus test of every sensor or actuator. Historical tests cover RGB, external LEDs, IR loopback, camera capture, mic recording, and detector programs. Neo has a live Linux `rc0`, active IR protocol service, and scanner status `ready=1`; an actual remote button event and TV IR control remain unverified.
- **OLED?** Neo's display worker is running and reporting status; Noob saw Iris's face during the troubleshooting session. That is stronger evidence of visible operation than the earlier software-only test. Long-term display recovery still needs observation.
- **Neo LEDs?** `noob-neod` is active and pin 23 reports a claimed low output. Driver/API tests and an ESP-to-Neo LED test are documented; visible operation of every additional LED and its physical resistor/wiring is not established.
- **Speaker?** ALSA enumerates the PCM5102A, and earlier playback completed without an API error. No human has yet confirmed audible sound, so the speaker issue is open.
- **Hall sensor?** I found no Hall sensor pin, driver, function, or current test in Iris/Neo's source and docs. It remains an original-design item, not an installed verified sensor. Confirm its board, pin, and wiring before adding it to the current pinout.
- **USB reconnection?** The combined image has historically re-enumerated after reboot. The 2026-11-29 bad-link episode produced repeated disconnects before Noob changed the cable; after replacement, the current Neo boot showed one Iris enumeration and no later USB disconnect. Automatic recovery from an unplug/replug or prolonged outage is still untested. First resilience work should observe link loss, retry boundedly, preserve Neo events, and recover services without rebooting either board.

### Recommended responsibility map

Rose's division is sound as a target. Keep the hardware drivers and quick reflexes on ESP32/Neo; put durable raw event capture and a small offline rule layer on Neo; put interpretation, windows, agent, coding, memory, and journal on Nexus. Treat Ada as a proposed inference backend pending a live route check. Aigel can diagnose and suggest sensory mappings, while Iris's agent owns her actions and journal. The first milestone is a Neo collector with durable buffering and proven USB recovery; then connect Nexus processing and agent tools.
