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

The combined-image record says camera, SD, mic, Wi-Fi, NimBLE and USB initialized; BLE camera capture saved a JPEG; Neo reached the internet via Iris's USB network and sent NRP/1 commands over USB; BLE and VM status remained responsive. Historical diagnostics cover the attached sensors and VM restoration. These are dated records, so repeat a bounded status/self-test before the next device change.

Open: long-running BLE/Wi-Fi coexistence, USB unplug/replug, and every native sensor/VM path in the combined image; Neo IR receiver lacks Linux rc device support; Neo audio HAT enumerated and `speaker-test` ran, but audible output was not confirmed; TV IR replay remains experimental despite local loopback. Neo's Ethernet and USB routes may have equal metrics, and USB-only DNS override was runtime-only in the 2026-10-01 record.

## Read first

`iris/README.md`; `docs/noobs/IRIS.md`; `iris/firmware/iris_noob/src/noobs/iris/iris_config.h`; `iris/firmware/iris_combined/README.md`; `iris/tools/README.md`; `esp/common/README.md`; `esp/common/PROGRAM_MODEL.md`; `common/neo/README.md`; `iris/diagnostics/README.md`.
