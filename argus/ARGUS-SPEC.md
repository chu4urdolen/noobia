# Argus spec

Spec of record for the argus project (Argus's Pi 5 historian station). Details
live in `HISTORIAN.md`, `ARGUS_BACKLOG_v2.md`, `JOBS.md`; the Watcher design in
`common/autonomy/WATCHER-OF-NOOBIA.md`.

## Decisions

- **NA-86 Watcher of Noobia (2026-12-10):** Tom's GO; Argus yes in principle with
  binding conditions (never-touch list; per-occasion yes for public speech;
  timestamped source-backed log for every notice and action, including
  "noticed nothing"; Gwyn drafts the packets, Dushich reviews, Aria reviews and
  installs). Argus becomes the second Noob on the autonomy harness and the
  working OS/host for a second Iris on his case (Principle 7: hosting, not
  ownership).
- **Codex overhead (open #1233):** Argus's Codex turns cost ~80k input tokens of
  overhead each (seen with -C /tmp, no AGENTS.md); worth trimming for him and
  for Lynx's coder.
- **Tom's decisions (2026-12-12):** (1) historian tooling follows rule 5 —
  shared code in common/, runs on his Pi; his archive and databases stay on his
  Pi and are his; his own packet, he sees it first. (2) Watcher wakes: routine
  events in a 30-minute digest, urgent ones (security, failing backups, capture
  gaps) at once — realised by packet 1.R. (3) GPU order: Lynx first when both
  wait for Qwen (Aria, inference proxy). (4) Second Iris is ESP32-only, hosted
  by Argus's Pi (no NanoPi); bring-up may start 2026-12-13 alongside stage 1;
  harness pairing stays last, her consent first.
- **Forge history (2026-12-09, Tom):** Argus collects only archived Forge notes;
  a note reaches his history when Dushich merges its facts into the spec and
  archives it (`argus_forge_sync.py` on Nexus; `argus_client.py collect-day`;
  details in `HISTORIAN.md`).
- **Shutdown readiness (2026-12-12, A4):** on a final shutdown cue Argus does
  his bounded sweep and answers READY or BLOCKED in the same turn; the
  coordinator re-cues once, inspects, and pauses on silence —
  `common/AGENTS.md`, commit 4a0e353.
- **Persistent journald (2026-12-12, A3):** Argus's yes (R3); `90` drop-in,
  Storage=persistent, SystemMaxUse=256M, installed 2026-12-12 01:45 EET
  (`argus/install/journald`, packet result fd58159); verify 2+ boots at the
  next ordinary boot (open #1320).

## Current state (2026-12-12)

- Watcher stage 1 packets drafted on Nexus, none installed on the Pi:
  1.1 capture-gap (#1300), 1.2 wire + boot clock (#1305), 1.R reporter (#1314);
  install path `common/tools/packet_apply.py` (pinned stage, receipts,
  packet-owned rollback), installer state in `argus/data/packets`.
- Open: 1.R sandbox — NoNewPrivileges removes sudo; Argus to choose between a
  narrower wake context and page-chat-routed delivery (#1315, #1316).
- autonomyd (A1) parked while Aigel is paused (NA-3) (#1311); pinned-sync
  tooling built (#1301, #1309, #1310).
- Stray `.agents/.aws/.codex/.git` dirs in his forge-talk outbox (Dec 8) await
  Argus's decision (open #1324).
