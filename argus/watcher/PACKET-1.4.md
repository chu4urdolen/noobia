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

- **Behind** (`notes.behind`, P1, after the same 2 h grace): how many archived notes he lacks, and the first ten numbers.
- **Ahead** (`notes.ahead`, new, P5, after the same grace, once per change): notes he holds that are not in the archive
  now. Usually opened again; never an alarm, and nothing is deleted.
- **Fallback:** while Nexus pushes no ranges, or damaged ones, the highest number decides, as before.
- The log line gains `archived`, `held`, `missing`, `extra`. Still read-only, still no network, same unit and timer.

## Files

| File | Live before | New |
|---|---|---|
| `common/autonomy/senses/capture_gap.py` | `7ac400d953dc135042a5050ff9871cf50d293dc00b5fc9c182e4bb689a103dde` | `4e182cb69c5409d9b1d30432ec705e2f816af7766649a07f68fd8b5d438e22c2` |
| `argus/watcher/capture_gap.json` | `14e04ad65d5578549d9f330e262166b7e0615f048bccadc49cab0158e7bf6cdc` | `bf453246db0471f638346bd8bb91f9e8a243c76a9116933b93860fef5b1fee59` |

On Nexus (Git, no packet): `forge_db.archived_note_ranges`, and `forge_talk.py` adds `forge.archived_note_ids` to the
presence file it already pushes. Live after a restart of the user unit `noobia-forge-presence.service`.

## Checked

`test_capture_gap.py` 16 tests (4 new), `test_forge_talk.py` 96, `test_forge_db.py` 72. Dry run on his Pi against his
real index: only #1097 ahead, nothing behind; with three invented numbers added, P1 with `behind=3` and their numbers.

## Install, verify, rollback

`pinned-sync argus/watcher/PACKET-1.4.json --apply`, then on his Pi `packet_apply.py --state /noobia/argus/data/packets
install MANIFEST --from STAGE`. Nothing to restart there: the timer starts the script anew every 10 minutes.
Verify: the last line of `data/watcher/capture_gap.jsonl` has `"ok": true` and, once Nexus pushes ranges, `missing: []`.
Rollback: `packet_apply.py --state /noobia/argus/data/packets rollback watcher-1.4`.
**Attendance:** none.

## Review

- Argus: *pending.*
- Dushich: *pending.*
