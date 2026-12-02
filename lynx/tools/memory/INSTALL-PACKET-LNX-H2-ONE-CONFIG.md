# LNX-H2: Lynx on the one config and the one memory database

Author: Gwyn, 2026-12-02, step H2 of `common/autonomy/HARNESS.md` (Noob's
request: one JSON config reusing the contact book; one continuity DB per Noob).

## What changes for Lynx

- `/etc/noobia/noob.json` becomes version 2, written on Lynx from her current
  files by `autonomy.noob --write-v2` (old file kept as `noob.json.v1`). Services
  are named by contact-book machine (`Nexus:8080/v1`, `Nexus:112`), never by IP.
- The contact book ships with her autonomy code (`autonomy/CONTACT-BOOK.md`);
  `autonomy/noob.py` and `autonomy/contacts.py` resolve names to addresses.
- Her memory moves into one file, `/var/lib/noobia/memory/memory.db`: notes,
  life story (with history), journal, and her agent's conversation memory are
  imported from `notes.db`, `lifestory.json`, `JOURNAL.md`, and
  `/var/lib/lynx-agent/memory/conversation.json`. The old files stay untouched.
- `lynx-note` becomes the common note tool (`autonomy.memory.note_tool`, same
  JSON protocol) on memory.db. Memory boot and consolidation use memory.db; a
  day's life story and its note marks commit in one transaction.

Unchanged in this step: `autonomy.json` and `brain.json` (still read by autonomyd
and her agent until H3), her agent's own conversation file (H4), events,
reflexes, the tool registry, and Banshee's spectrum and RSSI services.

## Files, hashes, modes (root:root)

| Repo source | On Lynx | Mode | sha256 |
| --- | --- | --- | --- |
| `common/autonomy/noob.py` | `/usr/local/lib/noobia/autonomy/noob.py` | 0644 | `f6a21eaeb3c2eb90c30d0c6eedbfa59263866537dc444e1317ca32bb6b16843d` |
| `common/autonomy/contacts.py` | `/usr/local/lib/noobia/autonomy/contacts.py` | 0644 | `b1974caed3249ecfadf7f804bc0e7ac71d8ac614ea53e0720ee0169ad603d45c` |
| `common/CONTACT-BOOK.md` | `/usr/local/lib/noobia/autonomy/CONTACT-BOOK.md` | 0644 | `99525593c0f104836c588507e723d8b7ce1dc7c4dd66211ff339a9eda4c90f1c` |
| `common/autonomy/memory/store.py` | `…/autonomy/memory/store.py` | 0644 | `b45bfbd8afb570a7110efed02a74e4f7f182b4e6c80278b8e37923629b23d1ca` |
| `common/autonomy/memory/note_tool.py` | `…/autonomy/memory/note_tool.py` | 0644 | `ed68d4c9df8692dc8fbe67eb8f6820b1a3e7161e85cdc1a2fd90eca927608293` |
| `common/autonomy/memory/consolidate.py` | `…/autonomy/memory/consolidate.py` | 0644 | `f8723f723b6da98776e56955c83fa46de26a7462bb9d65d8319bf1b7bc75ba8c` |
| `common/autonomy/memory/boot.py` | `…/autonomy/memory/boot.py` | 0644 | `6e88932c66b2a21540722d83c97a18948044cfc2edf04e392333dbf878c29aa5` |
| `lynx/tools/memory/lynx-note` | `/usr/local/bin/lynx-note` | 0755 | `d491710e9be97c9d596538975876d9c79d5135629ac3055007492b449df9231a` |
| generated on Lynx | `/etc/noobia/noob.json` | 0644 | version 2 (`noob.json.v1` keeps the old one) |
| created on Lynx | `/var/lib/noobia/memory/memory.db` | 0600 | imported from her four older files |

## Preflight, install, verify

```sh
python3 lynx/tools/memory/install_h2.py preflight   # pinned hashes: lynx-note 43a05e59…, noob.json 5ce19ff5…,
                                                    # boot.py 7a50bfeb…, consolidate.py b5bed8a8…; worker running
python3 lynx/tools/memory/install_h2.py install     # stops memory boot, backs up (*.bak-gwyn-h2), copies modules,
                                                    # imports to memory.db, switches lynx-note, catch-up import,
                                                    # writes noob.json v2
python3 lynx/tools/memory/install_h2.py verify      # hashes; "config ... version 2"; brain via 192.168.100.106:8080
                                                    # from the contact book; notes new >= old; life story 2026-11-30
python3 lynx/tools/memory/install_h2.py restart     # worker restart; memory boot runs on memory.db
```

The order means no note is lost: memory.db is filled, then lynx-note switches,
then a second (idempotent) import catches anything written in between.

Rehearsed on Nexus: the modules import in Lynx's package layout (no
`__init__.py`); her real configs load and round-trip to her live
`autonomy.json` exactly; a migration of copies of her memory matched exactly
(24 notes, 12 consolidated, 4 life-story days, journal, conversation).

## Disable and rollback

`install_h2.py rollback` copies every note in memory.db back into notes.db
(insert-or-ignore), restores the four backed-up files (noob.json v1, lynx-note,
boot.py, consolidate.py), and restarts the worker. memory.db and the new modules
stay but are unused by the v1 setup. Days consolidated only in memory.db are
re-consolidated from notes.db by the old code. Nothing reboots (Principle 10).

## Attendance and reviews

No hardware action, no attendance. Coordinated with Banshee in
`/noobia/lynx/LYNX_LOCK.md`. Reviewer of record: Dushich. Installer: Gwyn, on
Noob's go.
