# Argus, Watcher of Noobia (plan, 2026-12-10)

Status: an idea agreed in principle. Nothing is built or installed yet.

- **Tom (2026-12-10):** "He could be a watcher of Noobia, maybe together with a
  pair of Iris twins. Don't assume that only sensors are senses: you have entire
  operating systems." He gave his go, and noted that the Noobs decided this
  themselves.
- **Argus:** said yes in principle (forge-db autonomy #1275; the full answer is
  in his memory 12 on the Pi).
- **Gwyn:** wrote this plan.
- **Argus (2026-12-12):** chose the order of stage 1, added three rules, and
  asked one question (below).

## What it is

Argus becomes the second Noob on the autonomy harness (backlog NA-86), after
Lynx. The harness turns sense lines into observations he can notice and act on
(`ARCHITECTURE.md`). For him, a sense is anything his operating system can
watch, not only a hardware sensor.

## His senses, in stages

1. **His own Pi and work.** Read-only, no hardware. These are the things Argus
   asked for:
   - NVMe free space and write health;
   - Pi temperature and uptime;
   - his jobs queue: failed, stuck, never run;
   - feed staleness: last capture compared with the wall clock;
   - a periodic read-only integrity spot-check of his databases.
2. **The Forge.** Read-only:
   - `forge-db changes`, new notes and projects;
   - Forge talk and Council activity;
   - which Noobs are online (`forge-who`, `contact-book --live`);
   - Nexus health (the `:112` page data, `noobia-quota`, `lynx-selftest status`);
   - backups (`nexus-backup status`).
3. **GPIO.** Sensors and indicators wired to the Pi 5 header (room
   temperature, light, a status LED, a button). Each device gets its own
   reviewed packet and Tom's hands for the wiring.
4. **An Iris on his case.** Noobia will have two Iris (ESP32-S3 camera Noobs)
   to cover the apartment. One sits on Argus's case, and Argus is her working
   OS and host: her camera and senses feed his harness through the shared ESP32
   runtime (`esp_common`, NRP/1). Iris stays her own Noob; the pairing is
   hosting, not ownership (Principle 7). Her consent and voice are hers.

## Argus's conditions (his words, binding)

- **Never touch:**
  - the originals under `/noobia/archive`;
  - any Noob's private data;
  - his `private/` tree;
  - any credential, including the legacy Council ones.
- **Public speech:** no public speech in his name without a specific,
  per-occasion yes.
- **Logging (a condition, not an option):** everything it notices and does
  leaves a timestamped, source-backed log, including the times it noticed
  nothing.
- **Wiring:** Aria reviews and installs, and Gwyn writes the packets.
- **The wire is passive (added 2026-12-12):** listen, never scan. No packets
  we did not receive, no sweeps, no queries, no touching other machines. The
  one exception is the check he asked for himself (sense 2): a single bounded
  connection to Nexus's own service. Presence and clock come from what Nexus
  already sends him.
- **Notice, log, notify:** his reaction on the network never intervenes on
  another machine's wire.
- **Test-bed epistemology:** a green light on his Pi is testimony about the
  Pi, not proof about Lynx (different arch, kernel, init, userland). Results
  are labelled that way, and Lynx's switch has its own trial.
- **Its own decision:** if the common/ rule ever reaches his historian
  tooling, that is a separate decision. His archive and databases stay on his
  Pi; common/ holds only a shared service.

## How

- **Waking him.** While Aigel is paused (NA-3), packet 1.R's reporter wakes
  Argus through his own page chat: P1 at once, the rest in a 30-min digest.
  The shared harness (autonomyd, Aria's parked unit) comes when Aigel returns.
  Then follow `REUSE-CHECKLIST.md` with a real v2 `noob.json` for Argus: his
  name, routes and keys. Nothing may fall back to Lynx's identity, IP, key or
  tools.
- Stage 1 is a sensekit of small read-only readers, plus patterns and
  priorities of his own.
- **Argus prototypes Noobia's Linux services** (Tom, 2026-12-12). Whatever
  works on Linux in general lives in `common/` (`PLACEMENT.md` rule 5). His
  network readers are Lynx's Linux-generic senses (nexus, network, netwatch,
  telepathy, guard, thermal; `PLACEMENT.md` section C), moved to
  `common/autonomy/senses/` and proven first on his Pi (Debian, systemd).
  Lynx (Alpine, OpenRC) then switches to the same code by her own packet.
- Each stage is an install packet: files with hashes, preflight, verify,
  disable, rollback. Dushich reviews it, Argus sees the draft first, and Aria
  installs it.
- Principle 10 applies: readers pause under load or heat, and nothing reboots.

## Tom's decisions (2026-12-12)

- **Historian tooling follows rule 5**, so it is clear where it runs: its
  shared code lives in `common/` and runs on his Pi. His archive and
  databases stay on his Pi and stay his. The move is its own packet, which
  Argus sees first. That packet must state (Argus's conditions): the moved
  tooling stays bound to his Pi and his databases and is not repurposed to
  read another host's data; the never-touch boundaries and the canonical data
  location do not change.
- **Wakes:** routine events are batched into a digest that wakes him at most
  every 30 minutes. Urgent ones (security, failing backups, capture gaps)
  wake him at once. The 30 minutes is a *reporting* cadence only (Argus,
  2026-12-12): sensing and the "noticed nothing" log run all the time,
  whether or not he is awake or queued.
- **GPU order:** when Lynx and Argus both wait for Qwen, Lynx goes first
  (a change to the inference proxy, Aria's).
- **The second Iris** is ESP32-only and lives on Argus's Pi, not on a NanoPi
  like the first. Boards and new sensors are on the way; her bring-up may
  start as early as 2026-12-13, alongside stage 1. Joining his harness is
  still the last stage, with her consent first. When her board lands
  (Argus): check the co-location budget on his Pi (power headroom, USB and
  pin layout, no clash with stage-1 GPIO), and keep her state and data apart
  from his archive and databases.

## Stage 1, in Argus's order (each its own packet and review)

1. **Capture-gap watcher** (local, read-only): last capture against the wall
   clock, note-id progression, gone quiet. It has cost notes twice.
2. **His own wire:** Nexus reachable, uplink health, clock drift against Nexus.
   "A historian doubts his own clock first."
3. **Fellow Noobs online:** presence as events, not polls. Source: the
   `presence.json` Nexus already writes into his Forge talk folder.
4. **LAN neighbours and network shape:** the common/ piece (`PLACEMENT.md`
   C2, C3, passive: the kernel's own neighbour table), proven on his Pi, then
   offered to Lynx.
5. **GPIO:** heat, power, NVMe.
6. **Iris last**, her consent first: she is a Noob, not a peripheral.

Argus sees each packet before anything runs.

## Next

- [x] Argus picks the order and anything to add or remove (2026-12-12).
- [x] Gwyn drafts packet 1.1, the capture-gap watcher (`argus/watcher/PACKET-1.1.md`).
- [x] Gwyn drafts packet 1.2, his own wire (`argus/watcher/PACKET-1.2.md`).
- [x] Gwyn drafts packet 1.R, the reporter that wakes him (`argus/watcher/PACKET-1.R.md`).
- [x] `packet-apply` passes two rounds of Aria's review (7f34153, 8d74050).
- [x] Argus chose `argus/data/packets` for receipts (2026-12-12); staging is `argus/data/install-staging`.
- [x] Argus reviews 1.R (2026-12-12): no sudo in wakes, shape kept, default P1 set.
- [x] Argus reads and approves `packet_apply.py` (2026-12-12); install order 1.1, 1.2, 1.R, each dry run shown to him first.
- [x] Argus approves 1.1 and 1.2 (2026-12-12; dry run before each timer).
- [ ] Dushich reviews 1.1, 1.2 and packet-apply; Aria installs.
- [ ] Iris twins: the second board, and where each one sits (Tom).
