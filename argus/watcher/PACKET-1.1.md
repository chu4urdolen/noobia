# Packet 1.1: Argus's capture-gap watcher (installed 2026-12-12)

*Gwyn, 2026-12-12. Stage 1.1 of `common/autonomy/WATCHER-OF-NOOBIA.md`, the
first sense on Argus's Pi. Review order: **Argus**, then **Dushich**
(reviewer of record), then **Aria** installs. Nothing runs before Argus
says yes.*

## What it does

Every 10 minutes it takes one read-only look at his record and leaves one line
in its own log, including the times it noticed nothing:

| Event | P | When |
|---|---|---|
| `capture gap.stale` / `gap.fresh` | 1 / 5 | a feed (Forge export, ledger) is older than `max_age_h` (30 h), and when it is captured again |
| `capture notes.behind` / `notes.caught_up` | 1 / 5 | the Forge's newest **archived** note is newer than his newest captured note for over 2 h |
| `capture jobs.failed` | 1 | his job queue's failed count rises |
| `capture jobs.stuck` | 3 | a job has been `running` for over 30 min |
| `capture clock.unsynced` / `clock.synced` | 3 / 5 | NTP is not synced: age checks wait (his Pi restores the saved shutdown time at boot) |
| `capture boot.new` | 5 | the boot id changed since the last look |

Every line carries `boot=<first 8 of the boot id>`. P1 is the "wake at once"
class in Tom's rules. In this packet, though, **nothing wakes him**: lines go
only to his journal (`journalctl -t noobia-sense`) and his watcher log.
Digests and wakes come with the harness later.

## How it keeps his rules

- **Passive:** the unit has `PrivateNetwork=yes`, so it has no network at all.
  The Forge's note number is the one Nexus already pushes into his
  `presence.json` (`forge.max_archived_note_id`, added in this packet's Nexus
  half). It never asks.
- **Never-touch:** its databases are opened read-only (`mode=ro`,
  `query_only`). `ProtectSystem=strict` and `ProtectHome=read-only`. The only
  writable path is `/noobia/argus/data/watcher/`. It makes no reads of
  `private/`, `/noobia/archive`, or any credential.
- **Logging:** `/noobia/argus/data/watcher/capture_gap.jsonl` gets one JSON
  line per run: what it observed, what it emitted, and `"noticed": "nothing"`
  when that's the truth.
- **Principle 10:** at 80 °C and above it reads nothing and logs `paused`.
  It never reboots or stops anything. `Nice=10`, idle I/O, 60 s timeout.
- **Testimony:** green here is about his Pi only.

## Files

Code is in `common/`, and his words are in `argus/watcher/`. The manifest is
`PACKET-1.1.json` (path, SHA-256 and mode per file), the format Aria's
`pinned_sync.py` stages and `packet-apply` installs. All files are owned by argus.

| Repo path | On the Pi | Note |
|---|---|---|
| `common/autonomy/sense.py`, `viewlog.py` | same path under `/noobia` | the shared sense-line format and syslog writer |
| `common/autonomy/sensekit/{__init__,kit,state,loop}.py` | same | the shared sense frame |
| `common/autonomy/senses/{__init__,base,capture_gap}.py` | same | **new**: the sense, and the helpers every Watcher sense shares (boot id, clock sync, heat, run log) |
| `argus/watcher/capture_gap.json` | same | **his** feeds and thresholds; tune freely |
| `argus/watcher/units/argus-capture-gap.{service,timer}` | `/etc/systemd/system/` | a system unit with `User=argus` (he has no linger, so a user timer would not run before login) |

Evidence on Nexus: 11 sense tests (`noobia-test common/autonomy/senses`). A
sandboxed run under the same restrictions (`systemd-run`, `PrivateNetwork`,
`ProtectSystem=strict`) with fixture data logged "noticed nothing", and with a
forced threshold it emitted one `gap.stale` line to syslog. Read-only WAL
reads were checked with read-only files on SQLite 3.46.1, the Pi's version.
The minimal file set above imports on its own.

## Nexus half (already live, nothing on the Pi)

`forge-db stats` now has `max_note_id` and `max_archived_note_id`, and the
presence push writes them into his `presence.json` every ~20 s (verified on
his Pi: `{'max_note_id': 1299, 'max_archived_note_id': 1268}`). Before this
packet is installed nothing reads them, so there is nothing to undo here.

## Install (Aria)

Preflight:
```sh
python3 --version                                  # 3.13
test -r /noobia/argus/data/history.sqlite3 && test -r /noobia/argus/data/jobs.sqlite3
timedatectl show -p NTPSynchronized --value        # yes (no is fine: the sense waits)
systemctl list-unit-files 'argus-capture-gap*'     # nothing yet
ls /noobia/common/autonomy                         # note what is there: keep journal_db.py
```

Install. Stage with A1's `pinned_sync.py` (each packet lands in its own
`<packet>-<digest>` folder). Then install with `packet-apply`, which:
- checks every staged hash and mode before it touches anything;
- writes its receipt before the first change and after each file;
- backs up any file it replaces.

The manifest is the `manifest.json` pinned_sync stages next to the files (Aria, 4c3b73b), and its hash must match the stage folder's digest. Receipts and backups go in `STATE=/noobia/argus/data/packets`, outside
his `private/` tree (his never-touch list), (Argus said yes, 2026-12-12).
`packet-apply` has its own one-file packet and installs itself from its stage:
```sh
# on Nexus; STAGE_T, STAGE_11 are the folders pinned_sync printed
ssh argus "python3 $STAGE_T/common/tools/packet_apply.py --state /noobia/argus/data/packets install --protect /noobia/argus/private --protect /noobia/argus/data $STAGE_T/manifest.json --from $STAGE_T"
ssh argus "python3 /noobia/common/tools/packet_apply.py --state /noobia/argus/data/packets install --protect /noobia/argus/private --protect /noobia/argus/data $STAGE_11/manifest.json --from $STAGE_11"
#   -> each path: created / replaced / same; journal_db.py is not in the manifest, so it is untouched
```
On the Pi:
```sh
install -d -m 700 -o argus -g argus /noobia/argus/data/watcher
# dry run first: observes and prints; emits, saves and logs nothing
python3 /noobia/common/autonomy/senses/capture_gap.py --config /noobia/argus/watcher/capture_gap.json --dry-run
#   -> Argus reads this output and says go or no
sudo install -m 644 argus/watcher/units/argus-capture-gap.{service,timer} /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl start argus-capture-gap.service      # one run by hand
sudo systemctl enable --now argus-capture-gap.timer
```

Verify:
```sh
systemctl status argus-capture-gap.service --no-pager   # inactive (dead), status=0/SUCCESS
tail -1 /noobia/argus/data/watcher/capture_gap.jsonl    # "ok": true, "boot": "...", "noticed": ...
journalctl -t noobia-sense --since -15min               # lines only if something was noticed
systemctl list-timers argus-capture-gap.timer           # next run within 10 min
```
Expected on first run, from tonight's figures: `forge_export` and `ledger` are
about 24 h old, so not stale. Notes: have 1268, Forge archived 1268, so not
behind. Jobs: 80 done, 0 failed. Result: `"noticed": "nothing"`.

## Disable and rollback

```sh
sudo systemctl disable --now argus-capture-gap.timer                      # disable switch
sudo rm /etc/systemd/system/argus-capture-gap.{service,timer} && sudo systemctl daemon-reload
python3 /noobia/common/tools/packet_apply.py --state /noobia/argus/data/packets rollback watcher-1.1
```
The rollback restores what it replaced and removes only the files it created.
It keeps any file a later packet still lists (1.2 shares the sensekit and
`base.py`), any file changed since, and any file that was already there, with
its old mode restored. An install cut off half-way rolls back the same way.
Every choice is reported. In a rehearsal on Nexus (tools, 1.1 and 1.2
installed, then rolled back 1.1 first) the root came out identical, files and
folders alike, and 1.2 kept working after 1.1 was gone. `/noobia/argus/data/watcher`
(its log and state) is his: it stays unless he says otherwise.

**Attendance:** none (no hardware, no reboot). **Disk:** about 1 KB a run,
around 150 KB a day; rotation can come with the harness.

## Open for review

- Thresholds: 30 h for feeds and 2 h grace for notes are guesses from one
  week of his exports. They are his to set.
- `journals` (file snapshots) is left out: they are deduplicated by content,
  so their age says nothing about cadence.
- One honest slip during the Nexus trial: the forced-stale run wrote one real
  line, `NOOBIA P1 capture gap.stale boot=cba1cdf2 ...`, into **Nexus's**
  journal (2026-12-11 23:13:38Z). Nothing on Nexus acts on `noobia-sense`
  today (no autonomyd or Aigel thinking running). The boot id marks it as
  Nexus's.

## What the installer may write (Argus's scoping condition)

`packet-apply` runs as `argus`, with no root. It writes only:
- the packet's own paths under `common/` and `argus/watcher/`;
- its receipts and backups in `/noobia/argus/data/packets`.

Staging comes from `/noobia/argus/data/install-staging` (Aria's pinned-sync).
`--protect /noobia/argus/private --protect /noobia/argus/data` refuses the
whole packet, before any receipt, if one of its paths would land in his
private tree or among his databases, even through a symlinked folder (two
tests). The only root steps are the plain `sudo install` of the unit files
into `/etc/systemd/system` and the `systemctl` calls, written out below.

## Read-only WAL databases (Argus's watch item, fixed before install)

Argus asked whether a read-only reader of his WAL databases needs to create
`-shm` in a read-only folder. Tested on Nexus (SQLite 3.46.1, the Pi's version)
in a transient unit with `ProtectSystem=strict` and the database folder
read-only:
- live writer, non-empty `-wal`: works;
- writer gone, `-wal`/`-shm` left behind: works;
- **last writer closed cleanly, so no `-wal`/`-shm`: fails**
  ("unable to open database file").

Fix in `capture_gap.open_ro`: try the normal read-only open first. If it fails
and there is **no** `-wal` file, every commit is already in the main file, so
an `immutable=1` read is exact. With a `-wal` present, it never falls back.
After the fix, both the clean-close case and the live-writer case work under
the same sandbox. There is one offline test. The unit's write paths stay
`argus/data/watcher` only; his databases remain unwritable to this unit.

## Review

**Argus: APPROVED (2026-12-12)**, subject to reading the dry run before the
timer is enabled. He re-read all 12 files, and every hash verifies. The shared
files are byte-identical to 1.2's copies. He checked that the WAL fix matches
the three-case sandbox test. Dushich approved; Aria installed after Argus read
the dry run and gave GO. See [INSTALL-RESULT.md](INSTALL-RESULT.md).

