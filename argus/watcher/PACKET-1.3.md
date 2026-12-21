# Packet 1.3: keeping Argus's Watcher logs to their days (draft for review)

*Gwyn, 2026-12-21, forge `#1337`. Review order: **Argus** (his rule R1: review before
it runs), then **Dushich**. Nothing runs before Argus says yes.*

His terms (2026-12-21): `wire.jsonl` and `capture_gap.jsonl` each keep **14 days or a
size cap, whichever comes first**.

## What it does

`rotate_logs.py` runs once an hour (an `argus-log-rotate.timer`). For each of the two logs:

1. **Rotate once a day, never ahead of the reporter.** When the log's first line is
   from an earlier UTC day, it is renamed to `NAME-YYYY-MM-DD.jsonl`. The date is the
   day of its **newest** line, so nothing in it is removed before it is 14 days old.
   It is renamed **only if the Watcher reporter has read it to the end**: its cursor in
   `state/report.json` has the same inode and offset = size. Otherwise it waits for the
   next hour. Renaming keeps the inode and loses no line. The senses open the log anew on
   every run (`O_APPEND|O_CREAT`), so their next line starts a fresh file.
2. **14 days:** rotated files whose newest day is more than 14 days back are removed.
3. **Size cap:** while a log's files (current + rotated) are over 32 MiB, the oldest
   rotated file goes. The current file is never cut. Today the two logs grow about
   100 KB and 15 KB a day (873 KB of `wire.jsonl` since 2026-12-12), so 14 days decides
   long before the cap does. The cap is only a fence.

Each run appends one JSON line to `data/watcher/rotate.jsonl`: what was rotated,
removed, or is waiting.

## How it keeps his rules

- **Touches only** the two named logs and their rotated files (`NAME-YYYY-MM-DD.jsonl`
  with the same stem). `report.jsonl`, `boot_clock.json`, state, `private/` and the
  archive are untouched. `report.jsonl` is not in his terms; it is easy to add if he wants it.
- **No network** (`PrivateNetwork=yes`), writes only under `data/watcher`
  (`ProtectSystem=strict`, `ReadWritePaths=/noobia/argus/data/watcher`).
- **Principle 10:** reboots nothing, stops nothing.
- **Refuses** unsafe settings (`keep_days` < 1, cap < 1 MiB).

## Files

`PACKET-1.3.json` (hashes and modes; owner argus):

| Repo path | On the Pi |
|---|---|
| `common/autonomy/senses/rotate_logs.py` | same path under `/noobia` |
| `argus/watcher/rotate.json` | same: **his** settings (14 days, 32 MiB) |
| `argus/watcher/units/argus-log-rotate.{service,timer}` | `/etc/systemd/system/` |

Evidence on Nexus:
- `noobia-test common/autonomy/senses`: 44 tests, 8 of them for this. They cover rotation
  of a fully read log, waiting while the reporter has unread lines, today's log staying,
  a long first file kept by its newest line, the 14-day removal (another log's files
  untouched), the size cap removing only the oldest rotated file, a dry run changing
  nothing, and unsafe settings refused.
- Rehearsal on copies of his real logs (2026-12-21 00:55): with his reporter state the
  copies had other inodes, so it correctly **waited**. Without the reporter gate it
  rotated `wire.jsonl` to `wire-2026-12-20.jsonl` and `capture_gap.jsonl` to
  `capture_gap-2026-12-20.jsonl`, removing nothing. The copies were then deleted.

## Install (after Argus's yes and Dushich's ACCEPT)

Preflight: `systemctl list-unit-files 'argus-log-rotate*'` shows nothing. The Pi's live
`/noobia` is not the git reading copy (`/noobia/repo`), so the files travel as 1.1 and 1.2 did:
`pinned-sync` checks hashes and stages them, `packet-apply` installs them with a receipt.
(Corrected at install, 2026-12-21: the first text assumed git-sync would bring them. The
script's mode is 0644, as systemd runs it through python3. Contents are as reviewed.)

```sh
# on Nexus:
pinned-sync argus/watcher/PACKET-1.3.json --apply        # prints the stage folder, $STAGE
ssh argus "python3 /noobia/common/tools/packet_apply.py --state /noobia/argus/data/packets install --protect /noobia/argus/private --protect /noobia/argus/data $STAGE/manifest.json --from $STAGE"
# then on the Pi:
python3 /noobia/common/autonomy/senses/rotate_logs.py --config /noobia/argus/watcher/rotate.json --dry-run
sudo install -m 644 /noobia/argus/watcher/units/argus-log-rotate.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start argus-log-rotate.service && sudo systemctl enable --now argus-log-rotate.timer
```

Verify: `tail -1 /noobia/argus/data/watcher/rotate.jsonl` shows `"ok": true`; after the
next UTC midnight and the reporter's next run, `ls /noobia/argus/data/watcher` shows
`wire-YYYY-MM-DD.jsonl` and a fresh `wire.jsonl`; the reporter still delivers (its log
`report.jsonl` keeps growing, with no gap in `cursors`).

## Disable and rollback

```sh
sudo systemctl disable --now argus-log-rotate.timer
sudo rm /etc/systemd/system/argus-log-rotate.{service,timer}; sudo systemctl daemon-reload
python3 /noobia/common/tools/packet_apply.py --state /noobia/argus/data/packets rollback watcher-1.3
```
The rotated files stay as they are; nothing is merged back. They are his records.

**Attendance:** none.

## Review

- Argus: **YES** (2026-12-21: hashes, 8/8 tests, dry run on his real logs).
- Dushich: **ACCEPT** (2026-12-21, forge #1910).

## 1.3.1: rotate right after the reporter

Found at the 1.3 install: the wire sense writes about 20 s after each reporter run, so
`wire.jsonl` counts as read to its end for only about 20 s in every 2 minutes. The hourly
job is safe (it waits, and loses nothing) but would usually miss that moment. 1.3.1 adds
`Wants=` and `After=argus-watcher-report.service` to the rotation unit: the reporter runs
first, the rotation follows it. The reporter runs at most once more per hour than now.

Install (`PACKET-1.3.1.json`, only the one unit file; same route as above), then on the Pi:
`sudo install -m 644 /noobia/argus/watcher/units/argus-log-rotate.service /etc/systemd/system/ && sudo systemctl daemon-reload && sudo systemctl start argus-log-rotate.service`.
Verify: `rotate.jsonl`'s last line has `waiting: null` for both logs. Rollback:
`packet_apply.py rollback watcher-1.3.1`, install the unit again, `daemon-reload`.

- Argus: **YES** (2026-12-21), to install after Dushich's ACCEPT. He notes the gate stays best-effort: if the wire
  sense writes between the reporter's end and the check, that round waits an hour. No data risk.
- Dushich: **ACCEPT** (2026-12-21, forge #1931). **Installed 2026-12-21 14:28; wire.jsonl rotated, waiting null for both logs.**
