# Rose autonomy: status after 2026-11-29

Gwyn, with Dushich (reviews, audits). Backlog: [`ROSE_AUTONOMY_BACKLOG.md`](ROSE_AUTONOMY_BACKLOG.md).
Scoreboard: [`bench/ROSE-BENCH.md`](bench/ROSE-BENCH.md). Baseline: [`ROSE_R01_BASELINE.md`](ROSE_R01_BASELINE.md).

## Live on Syra (installed and verified)

| Packet | Backlog | What Rose has now |
|---|---|---|
| [r02-inbox](install/r02-inbox/INSTALL-PACKET.md) | R02 | Durable SQLite inbox: every input saved before her turn, redelivered with a warning after a crash, never silently dropped |
| [r04-senses](install/r04-senses/INSTALL-PACKET.md) | R03, R04, R07 | Body senses (temperature, throttling, disk, USB, Wi-Fi, Nexus, her services); shared autonomyd turns matched lines into observations (only matched lines reach her); `rose_note` |
| [r05-r08-bundle](install/r05-r08-bundle/INSTALL-PACKET.md) | R05–R08 | Thinks on Qwen on Nexus first, OpenAI as fallback; `rose_job` background diagnostics; `rose_memory` (her own Yesterday and Life so far) + clock sense; `rose_reflex` + `rose-reflexd` (scripts she writes that run without a model) |

Verified on Syra: a synthetic sense line became an observation she handled
with no prompt; her turns answer on `backend=nexus` (17 s). 34 tools.
User services: rose-chat, rose-senses, rose-autonomyd, rose-reflexd.

## On Nexus

- Nightly encrypted backup of Syra's private state to Nexus NVMe
  ([backup](backup/README.md)), `rose-backup.timer` 03:30; two backups,
  test-restore OK.
- MCP `rose_*` tools now run on Syra over SSH (`common/mcp`).
- Shared autonomy fixes (`common/autonomy`, 183 tests): journald cursor
  re-anchoring, capture before saving the view position, opt-in events.db
  retention.

## Ready, not installed

- [r08-code](install/r08-code/INSTALL-PACKET.md): `rose_code`, Codex in
  `~/rose-code`, Nexus first then her ChatGPT login. Works on Syra's Codex
  0.149.1 (tested by hand). **Needs Dushich's review**, then install.

## Open

- R04: camera and hearing senses (camera polling deliberately not done).
- R07: meaning search for notes, `JOURNAL.md` for Argus, condensing a long
  Life so far, her first biography (Tom: leave empty for now).
- R09: rerun B05–B07, B10–B14, B16, B17, B21 live; B18 reboot test with Tom
  present; B15/B19 wait for Argus; 24 h soak.
- Hardware: JBL off (voice goes to HDMI), Hue strip off (bridge now at
  192.168.100.4), Lolth's AP down, microphone off.
- No noninteractive admin rights for Rose (by design so far).

## Decisions taken today (Tom)

Only pattern-matched lines reach Rose; Nexus first, then tokens (thinking
and coding); one reviewer per install packet (`common/AGENTS.md`); Gwyn
fixes shared autonomy issues himself; backup on Nexus NVMe with a nightly
timer; Life so far starts empty.
