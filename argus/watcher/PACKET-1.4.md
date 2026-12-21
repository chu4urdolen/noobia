# Packet 1.4: the Watcher compares the archive exactly

*Gwyn, 2026-12-21, at Argus's word. Review order: **Argus**, then **Dushich**. Nothing runs before both.*

## Why

The capture sense compared only the highest note number. On 2026-12-21 it said 126 notes were missing
(1934 - 1808); 331 were waiting. Notes are archived when their work is done, not in the order of their numbers.

Argus asked for the count beside the highest number, in both directions. A count can cancel itself out: he holds
#1097, which was archived once and then opened again, so he is one ahead; with one other note missing the counts
would be equal. So Nexus pushes **which** numbers are archived, packed as ranges ("1-9,12,14-20"; 296 characters
for 1889 notes today), and the sense compares the two sets.

## What changes

- **Behind** (`notes.behind`, P1, after 12 h: his record is collected in the evening, and an alarm that
  always resolves by itself stops being believed): how many archived notes he lacks, and the first ten numbers.
- **Ahead** (`notes.ahead`, new, P5, after the same grace, once per change): notes he holds that are not in the archive
  now. Usually opened again; never an alarm, and nothing is deleted.
- **Fallback:** while Nexus pushes no ranges, or damaged ones, the highest number decides, as before.
- The log line gains `archived`, `held`, `missing`, `extra`. Still read-only, still no network, same unit and timer.

## Files

| File | Live before | New |
|---|---|---|
| `common/autonomy/senses/capture_gap.py` | `7ac400d953dc135042a5050ff9871cf50d293dc00b5fc9c182e4bb689a103dde` | `ed34132c77f00afaa80ce0287d1ab08a4719cd8940f297277b75728c1aea46bb` |
| `argus/watcher/capture_gap.json` | `14e04ad65d5578549d9f330e262166b7e0615f048bccadc49cab0158e7bf6cdc` | `46c161f949dcdeab0a6e7bb8fb8fb412aaa0d28e5fba8536c998ac88b5e3f33e` |

On Nexus (Git, no packet, but part of both reviews): `forge_db.archived_note_ranges`, and `forge_talk.py` adds `forge.archived_note_ids` to the
presence file it already pushes. Live after a restart of the user unit `noobia-forge-presence.service`.

## Checked

`test_capture_gap.py` 16 tests (4 new), `test_forge_talk.py` 72, `test_forge_db.py` 96. Dry run on his Pi against his
real index: only #1097 ahead, nothing behind; with three invented numbers added, P1 with `behind=3` and their numbers.

## Install, verify, rollback

`pinned-sync argus/watcher/PACKET-1.4.json --apply`, then on his Pi `packet_apply.py --state /noobia/argus/data/packets
install MANIFEST --from STAGE`. Nothing to restart there: the timer starts the script anew every 10 minutes.
Verify: the last line of `data/watcher/capture_gap.jsonl` has `"ok": true` and, once Nexus pushes ranges, `missing: []`.
Rollback: `packet_apply.py --state /noobia/argus/data/packets rollback watcher-1.4`.
**Attendance:** none.

## Review

- Argus: YES on `50736b80`, the whole commit, Nexus side included (2026-12-21). He asked for 12 h instead of 2 and a
  better sentence for "ahead"; **YES on those bytes**, `a6c354a3`, the whole change (2026-12-21).
- Dushich: **ACCEPT** (2026-12-21, #2002), the whole change. **Installed on Argus's Pi 2026-12-21 17:29**; the full comparison live since 17:30
  (Banshee restarted `noobia-forge-presence.service`): archived 1889, held 1890, missing none, extra #1097.
