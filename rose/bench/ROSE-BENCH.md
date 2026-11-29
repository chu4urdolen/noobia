# Rose: B01–B21 against the Autonomous Noob standard (R09 scoreboard)

Standard: [`common/autonomy/AUTONOMOUS_NOOBS.md`](../../common/autonomy/AUTONOMOUS_NOOBS.md) §9,
adapted to Syra as backlog R09 asks. Gwyn, 2026-11-29. Statuses count only
behaviour exercised end to end **on Syra**; tests on Nexus are listed as
evidence toward a result, not as the result. (The shared `bench/runner.py`
hard-codes several PASS strings, so it is not used for Rose.)

Installed on Syra: R02 inbox, R04 senses + autonomyd + `rose_note`, the R05–R08 bundle
(Nexus-first thinking, jobs, life story, reflexes). Waiting: the coding route (review).

| ID | Capability | Status on Syra | Evidence / what is missing |
|---|---|---|---|
| B01 | Physical host, permissions | PARTIAL | Pi 5, Debian 13, user services, `ssh rose` key-only. No noninteractive admin (`sudo -n` asks a password; one sudo rule allows only `systemctl poweroff` for Aria's controller) |
| B02 | Hardware coverage | PARTIAL | R01 inventory with a tool per device. Unavailable now: JBL (off), Hue strip (off, bridge fine), Lolth (AP down), microphone (off by choice) |
| B03 | Sensory translation | **PASS** | 2026-11-29: synthetic `usb device.attached` line through Syra's journal became "Your packet test was plugged in." with the original line as evidence, inbox item 2, acked |
| B04 | Window policies | PARTIAL | Priority trigger live (P1, Rose-bound events are P1 by design). Time and count triggers covered by shared tests only |
| B05 | GPU backlog | PARTIAL | Inbox keeps work across inference delays: 300 numbered events with a crash every 7 claims, all delivered in order (Nexus). Not yet measured with Nexus inference on Syra (bundle) |
| B06 | Crash recovery | PARTIAL | `kill -9` mid-turn with the real server: interrupted item redelivered flagged, all acked in order (Nexus). Repeat on Syra after the bundle |
| B07 | Async diagnostic | PENDING | `rose_job net_check` built and tested (real detached job on Nexus); live after the bundle |
| B08 | Camera + detection | PARTIAL | `rose_camera` live: photo upright, detection metadata, shown on HDMI. No camera sense, by design (it would compete with the tool) |
| B09 | Aigel training | N/A | Aigel off for Rose: only pattern-matched lines reach her (Tom, 2026-11-29) |
| B10 | Self-created reflex | PENDING | `rose_reflex` + `rose-reflexd` built; acceptance test passes on Nexus (create, fire with no model, modify, remove, no loop); live after the bundle |
| B11 | Reflex lifecycle | PENDING | as B10 (versions, rollback, stop files, rate limit tested) |
| B12 | Local inference | **PASS** | Rose's turns run on Qwen on Nexus: live turn `backend=nexus model=qwen3.8-27b`, 17 s (2026-11-29). Codex 0.149.1 on Syra also worked on Nexus Qwen |
| B13 | Cloud fallback | PARTIAL | OpenAI is her backend today; fallback logic tested (14 tests). Live switch after the bundle |
| B14 | Offline continuity | PENDING | No backend: the item waits in the inbox without using attempts (tested); live after the bundle |
| B15 | Journal collection | NOT STARTED | `JOURNAL.md` for Argus not built; Argus collection not yet available |
| B16 | Personal notes | PARTIAL | `rose_note` installed (remember, search, recent; tested through the real tool registry). Not yet used by Rose live |
| B17 | Daily consolidation | PENDING | `rose_memory` + `clock` sense built, 19 tests incl. late notes and crash repair; live after the bundle |
| B18 | Reboot continuity | NOT TESTED | Needs a Syra reboot, which Gwyn does not do without Tom (Principle 10) |
| B19 | Historical archive | NOT STARTED | Depends on Argus |
| B20 | Recoverability | PARTIAL | Encrypted backup to Nexus NVMe nightly (03:30), test-restored (inbox integrity ok). Every packet hash-checked with rollback. A full restore onto a spare SD card is not yet rehearsed |
| B21 | Integrated autonomy | PARTIAL | Observation → decision with no human prompt happened once (B03 item, acked). Full cycle (observation → action or quiet → feedback → memory) after the bundle |

**Release gate (R09):** not reached. After the bundle is installed: rerun
B05–B07, B10–B14, B16, B17, B21 on Syra; B18 needs Tom present; B15/B19
need Argus; then the 24-hour soak.
