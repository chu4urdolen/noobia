# Dushich review 2 — R02-inbox (re-review) + R04-senses (first review)

- Reviewer: Dushich (sole reviewer of record per Tom's 2026-11-29 rule; requested by Gwyn)
- Date: 2026-11-29 · Base commit reviewed: 96af59a (shared tree was at 2638293 when this was written)
- Method: fresh `git clone --no-local /noobia` for manifest + test checks, full read of every
  packet file and all shipped code, `journalctl --after-cursor` failure mode reproduced on
  Nexus. No `packet.sh` command was executed (no Syra ssh from this runner); Gwyn's Syra
  preflight and staged-test trial runs are taken as reported and the Syra-specific parts
  (35 staged tests OK, preflights behaving as documented) are consistent with everything I
  could verify locally. Nothing was edited except this report.

## R02 VERDICT: APPROVE

Re-review of Gwyn's fixes for findings F1, F2, F4, F5, F6, F7 of REVIEW-dushich-1.md:

| Finding | Fix | Verified |
|---|---|---|
| F1 staged test layout | `packet.sh` now stages into a copy of Rose's real layout (`cp -a ../calls ../shell $t/; cp -p *.py $t/chatbot/`) and runs `test_inbox test_chat` there; failure path removes staged files **and** the backups, stops with nothing changed | code read; trial-run on Syra reported 35 OK; locally `cd /noobia/rose/chatbot && python3 -m unittest test_inbox test_chat` → `Ran 35 tests ... OK` |
| F2 prune only at restart | `server.py:127-131`: worker loop calls `inbox.prune()` hourly (`PRUNE_SECONDS=3600`), `prune()` still deletes closed items older than retention only (`inbox.py:203-209`) | code read; covered by suite |
| F4 late ack overwrites discard | `inbox.py:151-190`: `_close()` now takes `from_states`; `ack` restricted to `state='delivered'`; new test `test_late_ack_cannot_undo_an_operator_discard` | code read + test passes |
| F5 sense backlog can lock out humans | `inbox.py:59-66,112-114`: `human_reserve=50` gives human input a cap of `max_open+50`; new test `test_observations_cannot_lock_out_people` | code read + test passes |
| F6 prompt contradiction | `core.py:181-188`: instructions now branch on turn kind; human keeps "spoken automatically … do not call speech", sense turns say "NOT spoken; call rose_speech only if you decide to be heard"; new test `test_prompt_matches_the_kind_of_turn` | code read + test passes |
| F7 hard-coded UID 1000 | `packet.sh` verify now uses `/run/user/%d/rose-chat.sock' % os.getuid()` | code read; matches `server.py:16-17` socket logic |
| F3 preflight unverified | resolved by Gwyn running both preflights from a Syra-reachable login (reported, consistent with packet text) | accepted |

Regressions: none. `test_inbox test_chat` = 35/35 OK on the shared tree and (modulo the
known git-ignored `rose-shell`) in the fresh clone; full chatbot discover shows only the five
pre-existing `test_dashboard` GTK-display errors documented as F8 (headless Nexus only). The
five `NEW_*` hashes in `packet.sh`/INSTALL-PACKET.md all match the committed files
(`sha256sum -c` OK), so the R02 packet is self-consistent with the repo.

## R04 VERDICT: CHANGES NEEDED

**G1 (HIGH, blocks install) — `rose/install/r04-senses/MANIFEST.sha256:18` pins a `ranker.py`
that exists in no commit.** The manifest line is
`0949b47be30492d2e6374df71ab96183681aee556f239d8afad6e460bb5e0178  common/autonomy/ranker.py`,
but that hash is in no git object and no commit (`git cat-file`: not a valid object;
`--find-object` over all refs: nothing). The committed file was `1220f6a…` at 96af59a and is
`e42f066b…` at 2638293 (Banshee, "ranker: strip unfilled brackets and fix compass template").
Consequences, both verified:
- `cd /noobia && sha256sum -c --quiet rose/install/r04-senses/MANIFEST.sha256` →
  `common/autonomy/ranker.py: FAILED` (1 of 30 files) — the packet's own `sources()`
  preflight (`packet.sh:19-23`) therefore fails against the committed tree;
- same failure in a fresh `git clone --no-local /noobia`, so the install cannot be reproduced
  from the reviewed state and the file that would ship is not the file that was reviewed
  (the matching variant lived only in a transient working tree).
Fix: pick the committed `ranker.py` you want (either the pre- or the post-2638293 one — it is
shared live code other agents are changing, so commit the choice), regenerate the manifest from
a clean committed tree, re-run `packet.sh preflight` from a Syra-reachable login, and I will
re-review the delta (minutes, not a full pass).

Everything else audited clean:

- **Read-only senses** — `senses.py`: Body reads `/sys/class/thermal`, `vcgencmd`,
  `statvfs`; Usb reads `/sys/bus/usb`; Net reads `wlan0/operstate` + a 3 s TCP probe;
  Services runs `systemctl --user is-active`. Writes only to its own
  `~/.local/state/rose-senses`. No actuation anywhere.
- **Change-driven** — every `detect()` requires previous state and emits only on transitions
  (first pass records only; test `first_pass_only_records_state`); thermal uses 2 C hysteresis,
  throttle compares only bits 0-3, nexus lines carry a 300 s cooldown.
- **Priorities / Tom's rule** — every Rose-bound event is P1 with a pattern (test
  `every_rose_bound_event_has_a_pattern_and_is_p1`); `thermal.warm`/`disk.ok` are P3 with no
  pattern and provably do not reach Rose (test `unplugged_microphone_reaches_rose_and_warm_does_not`).
  With `combine: false` + `aigel.enabled: false`: P1 lines close the chunk at once
  (`trigger.py` priority trigger), matched lines are delivered (`harness.py _route`), unmatched
  lines are enqueued and then cleared in `harness.py:254` (`_flush`, `aigel_enabled` false) —
  i.e. only matched lines reach her inbox. The shared `event_priorities.json` catalog contains
  no keys that override these event names, so the in-code priorities stand.
- **No sudo, user units only** — both packets contain zero `sudo` invocations (comments only);
  the two units live in `~/.config/systemd/user/`, all `systemctl --user`; config/state under
  rose's home with 0600/0700 modes (install + verify enforce them).
- **Kill switch shared** — `autonomy.json` `kill_switch` and `rose/chatbot/server.py:17`
  `AUTONOMY_STOP` are the same file (`~/.config/rose-chat/autonomy.disable`); honoured by the
  adapter (`agent_link.py` `deliver`), the harness (`_step_disabled` discards, never replays),
  the chunker, and the chatbot worker (human-only processing). Test `kill_switch_stores_nothing`.
- **Principle 10** — no `reboot`/`poweroff`/`shutdown` in any shipped file; the services use
  `Restart=on-failure RestartSec=30` (systemd-supervised, not autonomous restart).
- **Flood bounds** — per-pattern cooldowns 30-300 s, adapter rate limit 6/min
  (`agent_link.Adapter`), harness `queue_max=20`, chunk window 60 s / 15 lines, inbox 500
  open + 50 human reserve, sense intervals 10-60 s, every subprocess/socket/journal wait has a
  timeout (5 s / 3 s / 20-120 s ssh).
- **Input loss** — human input always commits or raises (reserve keeps 50 slots); the only
  drop path is sense observations against a full inbox, which is logged as `failed`
  (`agent_link.py:186`) rather than silent (see R1).
- **Rollback** — stops and disables both units, daemon-reload, removes the shipped code,
  config and `rose_note.{sh,json}`, keeps state dirs (documented); safe on Syra because
  preflight asserts `/noobia/common` and the rose_tools subdirs do not pre-exist.
- **Tests** — `discover -s /noobia/rose/autonomy -p test_*.py` (from /): 19 OK;
  `discover -s /noobia/rose/memory -p test_*.py` (from /): 7 OK; `common/autonomy` (from
  /noobia): 172 OK; same suites OK in the fresh clone; `test_inbox test_chat` 35 OK.
  (10 loader errors appear if `common/autonomy` tests are run *from inside* that directory —
  `No module named 'common'`; pre-existing harness artifact, not in the shipped set.)

### Non-blocking findings (all fine to ship as-is, note for later)

- **R1 (LOW) — stale journal cursor is a silent permanent stall.** `views.py:211-231`
  (`_read_new_journald`): when `journalctl --after-cursor` fails (reproduced on Nexus:
  invalid cursor → `Failed to seek to cursor: Invalid argument`, exit 1), `read_new()`
  returns `[]` and the bad cursor is kept forever — no log, no re-anchor, autonomyd runs
  happily while reading nothing. INSTALL-PACKET.md:25's "a stale cursor after reboot is
  handled by journalctl seeking by time" is not implemented in the code. Reboot itself is
  fine (persistent journal), but after a journal vacuum that drops the cursor's entries the
  sense pipeline dies quietly. Suggest: on consecutive failures log + re-anchor at the tail
  cursor, or document `rm ~/.local/state/rose-autonomy/view-state.json` as the remedy.
- **R2 (LOW) — `events.db` grows without bound.** `events.py` `EventStore.capture`
  (line 82) stores every view line (including the P0 heartbeat, ~288/day) as `captured`
  and nothing in the R04 flow ever marks it resolved or prunes it (no prune method in the
  class; autonomyd only captures). Slow SD-card growth on Syra (low single-digit MB/year);
  worth a retention rule when the shared store is next touched.
- **R3 (INFO) — self-heartbeat masks `view.silent`.** The harness emits its heartbeat into
  the same `noobia-sense` view it reads (`autonomyd.py:147`, `harness.py _heartbeat`), so
  `last_line_at` always refreshes and the silence report can never fire while the daemon
  runs. No impact under R04 config (Aigel off; a silence line would be dropped anyway),
  but it would mask true liveness if Aigel is enabled later. Shared-architecture property.
- **R4 (INFO) — ranker deliveries have no retry.** If `adapter.deliver` fails (e.g.
  `InboxFull`), the message is dropped after a `failed` log (`agent_link.py:186`,
  test `full_inbox_fails_without_recording_the_id`); only the unexplained-line path gets
  queued. Bounded and protected by the R02 human reserve; acceptable.
- **R5 (INFO) — rollback message omits `~/.local/state/rose-senses/`** (also kept, like the
  two dirs it does name — `packet.sh` rollback echo; harmless bookkeeping).

## Test runs (this review)

| Where | Command | Result |
|---|---|---|
| shared tree (as instructed) | `cd /noobia/rose/chatbot && python3 -m unittest test_inbox test_chat` | `Ran 35 tests ... OK` |
| fresh clone | same | OK except the known git-ignored `rose-shell` case (F8, Syra-only asset) |
| shared tree | `cd /noobia && sha256sum -c --quiet rose/install/r04-senses/MANIFEST.sha256` | **`ranker.py: FAILED` (1 of 30)** → G1 |
| from `/` | `python3 -m unittest discover -s /noobia/rose/autonomy -p "test_*.py"` | `Ran 19 ... OK` |
| from `/` | `python3 -m unittest discover -s /noobia/rose/memory -p "test_*.py"` | `Ran 7 ... OK` |
| from `/noobia` | `python3 -m unittest discover -s common/autonomy -p "test_*.py"` | `Ran 172 ... OK` |

Note to author: the R02 fixes were exactly the right shape — clean, tested, no collateral.
For R04, G1 is a one-line manifest fix once you decide which committed `ranker.py` is the
intended one (heads-up: it is live shared code Banshee just modified in 2638293). R1-R5 do
not block install.
