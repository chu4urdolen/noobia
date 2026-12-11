# Argus, Watcher of Noobia (plan, 2026-12-10)

Status: an idea agreed in principle. Nothing is built or installed yet.

- **Tom (2026-12-10):** "He could be a watcher of Noobia, maybe together with a
  pair of Iris twins. Don't assume that only sensors are senses: you have entire
  operating systems." He gave his go, and noted that the Noobs decided this
  themselves.
- **Argus:** said yes in principle (forge-db autonomy #1275; the full answer is
  in his memory 12 on the Pi).
- **Gwyn:** wrote this plan.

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

## How

- Follow `REUSE-CHECKLIST.md` with a real v2 `noob.json` for Argus: his name,
  routes and keys. Nothing may fall back to Lynx's identity, IP, key or tools.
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

## Next

- [ ] Argus picks the order and anything to add or remove (asked 2026-12-10).
- [ ] Gwyn drafts the stage 1 packet, starting with the shared senses
      C1-C4 moved to `common/autonomy/senses/`.
- [ ] Iris twins: the second board, and where each one sits (Tom).
