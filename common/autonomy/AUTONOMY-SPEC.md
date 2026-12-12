# Autonomy spec

Spec of record for the autonomy project (the shared harness). Details live in
the docs: `ARCHITECTURE.md` (contract), `HARNESS.md`, `PLAN.md`,
`REUSE-CHECKLIST.md`, `WATCHER-OF-NOOBIA.md`, `PLACEMENT.md` (rule 5).

## Noobs on the harness

1. **Lynx** — first Noob on the harness (senses and reflexes; project: lynx).
   GPU order: Lynx first when both she and Argus wait for Qwen (Tom 2026-12-12,
   Aria at the inference proxy).
2. **Argus, Watcher of Noobia (NA-86)** — Tom's GO 2026-12-10; Argus yes in
   principle with binding conditions (never-touch list: `/noobia/archive`
   originals, any Noob's private data, his `private/` tree, any credential;
   per-occasion yes for public speech; timestamped source-backed log for every
   notice and action, including "noticed nothing"). A sense is anything his
   operating system can watch — his Pi's state, the Forge, GPIO, and a second
   Iris. Stage 1 order is Argus's own (`WATCHER-OF-NOOBIA.md`, 2026-12-12):
   1.1 capture-gap, 1.2 own wire + clock, 1.3 presence events, 1.4
   LAN/netshape, then GPIO, Iris last. Wakes: 30-minute digest for routine
   events, at once for urgent (security, failing backups, capture gaps) — Tom
   2026-12-12.

## Placement (rule 5, Tom 2026-12-12)

Anything that works on Linux in general lives in `common/`, not in a Noob's
folder. Argus's Pi (Debian, systemd) is the bed for prototyping networked
Linux services: his Linux-generic senses live in `common/autonomy/senses/` and
are proven on his Pi first; Lynx (Alpine, OpenRC) then takes the same code by
her own packet. A green light on his Pi is testimony about the Pi, not proof
for Lynx — results are labelled that way. His historian tooling: shared code
in common/, runs on his Pi; his archive and databases stay his.

## Decisions (2026-12-12, Tom)

1. Historian tooling follows rule 5; own packet, Argus sees it first.
2. Watcher wakes: 30-minute digest batches; urgent (security, failing
   backups, capture gaps) at once.
3. GPU order: Lynx first when both wait for Qwen.
4. Second Iris: ESP32-only, hosted by Argus's Pi (no NanoPi); bring-up may
   start 2026-12-13 alongside stage 1; harness pairing stays last, her consent
   first.

## Current state (2026-12-12)

- Stage 1 packets drafted on Nexus, none installed on the Pi: 1.1 capture-gap
  (argus #1300), 1.2 wire + boot clock (#1305), 1.R reporter (#1314). The
  reporter is chosen instead of autonomyd while Aigel is paused (NA-3); the
  autonomyd source stays parked (argus #1311).
- Install path: `common/tools/packet_apply.py` (pinned stage, receipts,
  packet-owned rollback), reviewed per revision (argus #1306, #1307, #1312,
  #1313).
- 1.R sandbox decision pending Argus: NoNewPrivileges removes sudo; his choice
  between a narrower wake context and page-chat-routed delivery (argus #1315,
  #1316).
- Argus Pi: persistent journald installed (argus #1320); shutdown readiness
  wording in `common/AGENTS.md` (argus #1297).

## Open work

- argus #1233: trim the ~80k Codex overhead per Argus wake.
- #1210: nexus_detect test-fixture image licences (replace with CC0/PD).
- argus #1311: autonomyd activation after the Aigel/NA-3 review.
- argus #1325: second Iris bring-up (may start 2026-12-13).
