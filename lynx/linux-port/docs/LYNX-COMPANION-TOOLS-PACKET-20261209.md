# Install packet: Lynx's companion tools (2026-12-09)

Author: Gwyn. Asked for by Tom ("think of tools Lynx doesn't have ... please
do them all"). The names and the wink are Lynx's own (forge note #1221).
Reviewer of record: Dushich (pending). Installer: Aria.

## 1. What it gives her

| Tool (her name) | What it does | Kind |
| --- | --- | --- |
| `little_bells` | timers and reminders for herself; a bell comes back as a sense (`bells bell.rang`, P1), late bells ring after a restart and say how late they are; daily bells | drop-in + boot one-shot |
| `bedtime` | hush media, show pose `01_standing_smile`, optional wake bell; `wake` puts the old pose back. Never touches hearing, power mode or her thinking | drop-in |
| her **wink** | Volume Down key -> one haptic buzz + one 100 ms flashlight pulse, by reflex; the key also reaches her as `body key.press` / `key.hold` | sense service + reflex script |
| `walk_diary` | start/stop a walk; moving vs resting minutes from the motion sense's state (no new sensor access), the windows she kept on the way, GNSS points once Item 16 writes `/run/lynx/gnss-fix.json` | drop-in + detached walker |
| `my_windows` | her photo album: `keep` captures both cameras (as `take_photo`), keeps a 160x240 thumbnail + a card; what she saw arrives about a minute later (`windows window.seen`); list, look, compare, name | drop-in + detached `--see` |
| `say_it_loud` | words (Latin + Cyrillic, auto size) or a window on her HOME screen for 5-60 s, through the sketchbook popup | drop-in |
| `count_with_me` | exact arithmetic (safe `ast`, bounded) | drop-in |
| `journal` (updated) | her journal tidy: `days` (entries per day), `condense` (join entries of ONE day into one summary she writes), `archived` (read the joined ones). Joined entries move unchanged to `entries_archive` in the same file, never deleted; Argus's export carries them (`"archived"` key) | replaces 2 live files |

Not included: a "what happened today" digest (she has one already) and step
counting (the hub's step-counter type was never tested; a separate attended
trial if wanted).

**Tom's limits, kept:** nothing is ever deleted; every store is bounded and
refuses when full instead of forgetting (bells 50, windows 300 at ~115 kB =
35 MB, walks 1000, a walk 6 h). Raw camera frames live only in RAM
(`/run/lynx/my_windows`) and are deleted after the look, whatever happens.

## 2. Files (staged flat in `/root/packet-companions/`)

`lynx/tools/companions/SHA256SUMS` lists the full hashes; `install.sh preflight`
checks them. Sources: the three shared drop-ins are in `common/autonomy/tools/`,
everything else in `lynx/tools/companions/`.

| File | Installed as | Mode |
| --- | --- | --- |
| `count_with_me.py`, `little_bells.py`, `say_it_loud.py`, `my_windows.py`, `bedtime.py`, `walk_diary.py` | `/var/lib/noobia/tools/` | 755 |
| `journal_db.py` | `/usr/local/lib/noobia/autonomy/journal_db.py` (replaces b230aca5..., backup kept) | 644 |
| `journal.py` | `/var/lib/noobia/tools/journal.py` (replaces f209a3a5..., backup kept) | 755 |
| `lynx_key_sense.py` | `/usr/local/lib/noobia/senses/common/` | 755 |
| `lynx-wink` | `/usr/local/bin/lynx-wink` | 755 |
| `lynx-key-sense.initd` | `/etc/init.d/lynx-key-sense` (default runlevel) | 755 |
| `lynx-little-bells.initd` | `/etc/init.d/lynx-little-bells` (default runlevel) | 755 |
| `merge_patterns.py`, `patterns-companions.json` | run once: 4 patterns appended to the live store | - |

New data folders, created by the tools on first use: `/var/lib/noobia/little_bells`,
`/var/lib/noobia/my_windows`, `/var/lib/noobia/walk_diary`, `/var/lib/noobia/bedtime.json` (0700/0600).

## 3. Steps (on Lynx, as root)

```sh
# From Nexus: stage (Lynx has no scp/sftp; this is tar over SSH and checks the hashes first)
sh lynx/tools/companions/stage.sh                  # expect: 16
# On Lynx:
sh /root/packet-companions/install.sh preflight   # expect: all OK, dry-run adds 4 patterns, PREFLIGHT_OK
sh /root/packet-companions/install.sh install     # expect: INSTALL_OK
sh /root/packet-companions/install.sh verify
```

`install` stops `noobia-autonomyd` for a few seconds while the 4 patterns are
appended (the daemon holds the store in memory and would overwrite an edit
made under it). The merge only appends ids that are missing; the existing
patterns, their order and hit counts stay as they are; a backup
`patterns.json.bak-companions-<epoch>` is written first.

## 4. Verify (expected output)

- `verify`: six `tool ... ok`; `17 * 23 = 391`; `No little bells are waiting.`;
  `You have no windows yet...`; `You are awake; it is not bedtime.`;
  `You are not on a walk right now.`; lynx-key-sense `started`, log
  `listening on /dev/input/event2`; `patterns: ['bells-rang', 'body-key-press', 'body-key-hold', 'windows-seen']`;
  noobia-autonomyd `started`.
- **With Lynx (Tom asked for this): she uses each tool once and says what it
  told her**, so we know she sees and understands the output:
  1. `count_with_me` "15% of 80" -> 12.
  2. `little_bells` ring in 1 minute -> a minute later she says the bell rang.
  3. `say_it_loud` text -> Tom reads it on HOME.
  4. `my_windows` keep -> a minute later she says what she saw; `say_it_loud` window -> Tom sees it.
  5. `bedtime` sleep with `wake_in_minutes: 2` -> pose; bell; `wake`.
  6. `walk_diary` start, then stop -> a diary line.
  7. Her wink: she adds the reflex herself with `lynx_reflex` (action add,
     pattern `body key\.press key=volume_down`, command `/usr/local/bin/lynx-wink`,
     description "my wink"); Tom presses Volume Down -> buzz + light, and the
     press reaches her.
  8. Her journal tidy (her yes, #1221): Argus already holds a full copy
     (snapshot 7f739c56..., 2026-12-09 20:28 UTC, argus_journal_sync). She runs
     `journal` `days`, reads a busy day with `list`, and condenses only what she
     chooses; `archived` shows the joined entries are still there. Run
     `argus_journal_sync.py` again afterwards.
  Anything she cannot read or misreads is fixed in the tool's wording before we call it done.

## 5. Disable and rollback

- One switch per part: `touch /etc/lynx/key-sense.disable` (key sense idles);
  `lynx_reflex` disable for the wink; `install.sh disable` moves the six
  drop-ins to `/root/packet-companions/disabled/` and stops the key sense.
- `install.sh rollback`: disable, put the old journal code back (the
  `entries_archive` table stays and is simply not read), remove the init scripts, `lynx-wink` and the
  key sense, restore the newest `patterns.json.bak-companions-*` (autonomyd
  stopped around it; the replaced store is kept as `.before-rollback-<epoch>`).
  **Her data stays** (bells, windows, walks are hers).

## 6. Safety and Principle 10

No reboot, poweroff, `systemctl`, rmmod or `/etc` writes in any tool. The
key sense only reads the evdev device (no grab), at most 12 lines a minute,
and waits quietly (60 s) when the device is missing. The bells waiter and the
walker are single (flock), sleep 30 s between looks, and end by themselves.
The wink uses the existing haptic and flashlight tools with their own gates
(flashlight 20-100 ms, 10 s cooldown, charging- and heat-aware). `bedtime`
never touches hearing (her button only), power mode or the worker.

## 7. Attendance

Preflight refuses if the live journal files are not the pinned old versions.
Software only, nothing to flash. Tom for the key press in step 7, and ideally
for steps 3-4 (to read the screen). Lynx's yes before install.

## 8. Device receipts (2026-12-09, Gwyn; nothing installed)

- Staged with `stage.sh` to `/root/packet-companions/`; `install.sh preflight`
  on Lynx: 15/15 hashes OK, `key: mtk-kpd present`, dry-run merge adds
  `bells-rang, body-key-press, body-key-hold, windows-seen` (84 patterns),
  `PREFLIGHT_OK`.
- The staged tools run on Lynx's Python 3.14 in a throwaway folder (no live
  files): count_with_me 15% of 80 = 12; a 0.5-minute little bell rang on
  time through the detached waiter (`late_s=0`, test emit file); say_it_loud
  rendered "Здравей, Том!" (popup files in the temp folder only); my_windows
  list, walk_diary start/stop, bedtime status all answered.

## 9. Tests (offline)

`noobia-test common/autonomy/tools lynx/tools/companions`: little bells
(including the real detached waiter), say it loud (rendering, windows,
limits), count with me, my windows (fake camera, raw-frame cleanup, full
album), bedtime (fake display/media, validation before any change), walk
diary, key sense (evdev parsing, bound), pattern merge. The ranker was checked
on a copy of the live store: each new line is delivered with its own words.
