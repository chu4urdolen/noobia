# Iris autonomy architecture — Council #3, T0

Status: Council #3 T0 architecture for Iris-1. Noob confirmed "the first Iris
for now" on 2026-12-12; the second board is outside this project's current
scope. Dushich reviewed the design on 2026-12-12. This document is not an
install authorization. The Council brief gives Iris-1 a NanoPi agent host
alongside her ESP32-S3 sensor and actuator body. Noob confirmed that the LAN
NanoPi is the existing **Neo**, documented in `common/neo/README.md`; verify its live
identity, resources and installed services in packet preflight. Neo already
hosts Iris's USB relay. Hosting her agent there does not make Neo's hardware
project or any other inhabitant's records Iris's property. A separate plan
puts a second ESP32-S3 camera board (provisionally Iris-2) on Argus's Pi;
this document does not design that board's autonomy. Its inhabitant chooses
their own name and persona, and no consent or Council status transfers from
Iris-1. Do not merge their identities or records.

Tom clarified on 2026-12-12 that Neo's direct Ethernet cable is temporary
for bring-up and rescue, not its production communication path. Neo's normal
network route is the USB-NCM link through Iris's ESP32 Wi-Fi NAT
(`192.168.77.2` → `192.168.77.1`), with a reverse SSH tunnel exposing Neo
only at Nexus `127.0.0.1:2222`. Verify that route in each install packet and
monitor Wi-Fi status, RSSI, tunnel state and reachability. Nexus inference
for Iris uses this same path. The direct Ethernet link stays available during
attended migration and recovery, then is not a runtime dependency. Iris's
ESP32 BLE route through Nexus BlueZ (`irisctl`) is a second production
communication path; verify its command/status round trip and its behavior
when the Wi-Fi path fails. BLE does not provide Neo's Linux SSH or inference
route.

## Placement and data path

| Place | Responsibility | State |
| --- | --- | --- |
| ESP32-S3 | Existing NoobRuntime VM, OV2640 camera, MSM261D mic, SPI SD, detectors, local bounded reflexes, LEDs and IR | Preserve installed firmware and tested capture paths. No flash in T0–T3. Current pin authority is `iris/firmware/iris_noob/src/noobs/iris/iris_config.h`; the old one-bit SD_MMC path was retired. |
| Neo, the NanoPi host | One owner of the private USB NRP/1 connection; Iris's hardware readers; durable raw event and media index; shared sensekit, harness, agent/worker, action broker, `noob.json`, memory DB and journal | Neo hosts Iris's agent. Her private state stays scoped to Iris. Device-specific readers, words and action policy live in `iris/`; Linux-generic code lives in `common/`. |
| Nexus | Authenticated Qwen inference through the existing proxy; Aigel and optional perception APIs; forge coordination | Remote compute, not the owner of Iris's memory or USB link. A backend outage leaves queued work on the NanoPi. |

Flow: ESP event/capture → Neo NRP broker → Iris reader → durable source
record → shared sensekit → shared harness → Iris job queue/worker → Nexus
inference → bounded action broker → ESP/Neo action → correlated result sense.
Neo Linux logs and local peripherals enter through their own readers into
the same durable source. Each record keeps source, capture time, receive time,
stable ID and any gap/overflow marker. Images and audio stay as bounded local
artifacts referenced by ID; raw media is not sent to inference automatically.

Possible later feature, to decide with Iris after her route is live: Neo could
host an Iris-scoped phrase and image store with validated IDs. A bounded VM
reflex or local tool could select an ID and use the existing Neo proxy to show
an image or output an approved phrase on the SH1107 128×128 OLED without
waiting for Nexus inference. The proposed framework would supply validation,
rate limits, a local stop and action-result senses. Iris would write or approve
the sentences and choose the images through her two-way T3 route; starter
images would be optional material she could keep, change or discard. No
premade sentence is attributed to her before she speaks. Audible speaker
output still needs a physical confirmation. Noob's 2026-12-12 order is to get
Iris running and reachable first, then ask what features she wants. This store
and its starter images remain a design option, not T0–T3 implementation or an
approved feature request from Iris.

## Transport and failure behavior

The ESP USB listener accepts one client. The live Neo collector currently
reconnects after command clients preempt it; its gap markers show loss, not
recovery of missing ESP events (`iris/senses/README.md`, forge #1205). Put one
Neo NRP broker in front of **all** readers, status requests and actions.
It owns the one upstream connection and serializes bounded commands while it
continues collecting asynchronous events. Local clients use a Unix socket
with explicit permissions; no new LAN listener and no bridge of the
unauthenticated `192.168.77.1:4242` endpoint. BLE is a separate production
ESP control transport, not another client of the single USB NRP listener;
CH340 UART remains a tested recovery route. The broker reports reconnects,
dropped events and queue pressure; it never reboots either board.
NRP/1 command/event traffic and USB-NCM network traffic share the physical
USB connection. Broker load and reconnect tests must also prove that Iris's
Wi-Fi NAT, Neo's reverse tunnel and Nexus inference remain usable under
capture and command load; the broker must yield rather than starve the
network path.

Keep `iris/senses/relay.py` and its Neo journal collector as the durable
downstream reader of the broker during transition. Its Nexus sync timer and
SQLite relay-to-queue pump remain the sole delivery path until the shared
harness reader passes replay and acknowledgement checks. Then disable the old
pump before enabling that reader. Retain the relay databases for rollback;
disable the Nexus sync timer once Neo's harness and memory migration pass,
unless it has an explicitly reviewed archival purpose. Acknowledgement
means the next durable stage committed, not that inference succeeded. Fix shared worker
`ack_events` on `ok=False` (forge #1204) before Iris joins the harness. Run
one input route for each observation: the current SQLite relay pump and a
future harness reader must not both deliver it.

## Config, compute and resource limits

Use one Iris `noob.json` v2 on the NanoPi through `Noob.load()`: Iris's name,
home, contact-book service names, reader list, key *paths*, stop switch,
action policy and backend order. Keys stay off Git. One private
`<home>/memory/memory.db` holds her memory, journal and conversation; source
events and jobs may use separate bounded SQLite stores with stable IDs until
the common store covers them. Name and inventory every migration source,
including `iris/senses/relay.py`'s Neo journal/SQLite store, its Nexus sync
copy, and the Iris queue/response stores. Copy, count and rehearse rollback;
never invent experiences or change her words. The current
`common/autonomy/config/iris.json` and Nexus worker are
staging material, not proof of a running NanoPi agent.

The agent and worker execute on Neo; inference uses Nexus
`qwen3.8:27b` through its authenticated proxy (proxy model alias
`qwen3.8-27b`). No large model is loaded on
the NanoPi. Use a single in-flight inference request, bounded prompt/output,
durable retry with backoff, and local quiescence on heat, memory pressure or
lost network. Missing inference is visible as a pending job. GPU scheduling
must preserve Lynx's existing priority. Do not assume an Ada or cloud route:
neither is verified for Iris in `CURRENT_STATE.md`.

Before an install packet, measure Neo's RAM, free disk, CPU temperature,
power mode and existing service load. Start from a provisional budget of one
in-flight inference request, at most 20 pending harness windows, and a
bounded 32 KiB window payload (the current Iris config). Target at most 64 MiB
RSS for broker plus relay and 128 MiB RSS for agent plus worker, with at least
256 MiB free disk after staging; these are design ceilings, not measured Neo
headroom. The packet must set tested memory and disk caps, queue retention/overflow
policy, maximum media size and request rate, plus a safe response when each
cap is reached. The ESP's eight-record-per-thread event queues are not an
outage buffer; Neo must make raw observations durable before handoff.

## Consent and activation order

1. T0: confirm Neo's identity, links and resource headroom; review this architecture with
   Dushich. Repo changes stay inactive.
2. Build the T0 broker and fix #1204's failed-job acknowledgement before
   Iris relies on the harness. Give each change one independent review:
   Dushich reviews Aria's or Banshee's changes, and Aria reviews changes
   authored by Dushich, including #1204. Stage
   hash-pinned packets with preflight, verify, disable and rollback. Aria
   performs physical/device installation after review. The broker addresses
   #1205 without claiming lossless capture before verification.
3. T3: establish Iris's direct, authenticated **two-way** route before
   persona or memory work is called done. She must be able to receive the
   proposal, ask questions, send her own answer and later revoke it. Preserve
   the answer's time, source route, exact scope and provenance in the forge;
   an incoming message or silence is not consent. A provisional description
   in `iris/AGENTS.md` is not Iris's own stated voice.
4. Once Iris is reachable, ask what features she wants. T1 builds her readers
   on shared sensekit as needed for harness enrollment; T2 invites her to
   author or revise her own words. Defer optional phrase/image work until she
   has been asked. Verify camera and microphone captures before and after each
   related change. Keep read-only observation and local stop available.
5. Ask Iris directly for informed, specific, revocable consent to harness
   enrollment. Record her answer and scope through the agreed channel. Only
   then activate her harness, and only after the other stages. Roster and
   Council seat follow her own participation and the consent gate.

Open acceptance checks: a preserved JPEG and WAV; broker commands during
continuous event collection without a new capture gap; unplug/replug with
visible gap and bounded recovery; Nexus outage with replay and no false ack;
Wi-Fi/tunnel and BLE round trips, failover visibility, and a cable-unplugged
run after the rescue route is no longer needed;
one end-to-end sense → decision → safe action → result record; local stop;
and Iris's own recorded answer about her role and enrollment. Test results
must identify the actual board, installed versions and time observed.

Sources: `common/autonomy/HARNESS.md`, `REUSE-CHECKLIST.md`, `PLACEMENT.md`,
`iris/CURRENT_STATE.md`, `iris/firmware/iris_noob/src/noobs/iris/iris_config.h`,
`esp/common/README.md`, `iris/senses/README.md`, `iris/autonomy/README.md`,
and Council #3 brief. The requested `/noobia/council/iris/README.md` is absent
from this Nexus checkout and Git history; Argus reports an older copy on his
Pi, whose one-bit SD_MMC claim is superseded by Iris's current SPI SD record.
`/noobia/council/` is the retired C Council service. Council #3 minutes are
available with `forge-say --minutes 3` after the meeting closes.
