# Argus install packet: the book, the operations log, and a backup that works again

- **Author:** Gwyn. **Reviewer:** Dushich. **Consent:** Argus, yes on 2026-12-18 after reading it in full and
  running its tests himself. **Attendance:** none.
- **Changes nothing by itself:** no memory is marked, no page is written. No service is restarted.

## What he gets

1. **The book:** `argus_book.py` with its own private database (see `HISTORIAN.md`, "The book of Noobia").
2. **The operations log:** he marks entries; nothing is moved or deleted, and a mark can be taken back.
3. **His sentence** in his role file, exactly as he wrote it.
4. **Backup:** it has refused to run since 2026-12-12, because his shared AGENTS.md became a link. It also had not been run
   since 2026-12-02, so none of his memories had a copy on Nexus. Now the link's content is saved, and the book is included.
   A rescue copy was made on 2026-12-18 14:15 (`argus/private/backups-rescue/20261218` on Nexus, integrity ok).

## Files (owner argus), same paths on the Pi

| File | Mode | Now on the Pi | New SHA-256 |
| --- | --- | --- | --- |
| `argus/tools/argus_book.py` | 0755 | new | `f143c9476cbf8c3b4624bf3aa4de90c3d02cd35f59090b5341757d8a2d3b56d5` |
| `argus/tools/argus_history.py` | 0755 | `44ae85ad528b…` | `8a20824b9f50a5c5028c8c351ac2fa7f34d89df37b2993fd07652d38d5e35304` |
| `argus/tools/argus_web_records.py` | 0644 | `9c4a15d5390a…` | `5b749e1e047a32609359af9760f8cf20a7d835e8fc1dfcadf4dc2ca02722b9be` |
| `argus/tools/argus_backup_source.py` | 0644 | `432cbaaa3a78…` | `dde68c4ef08dea36b02870e989db39e577b59a30e5ebe66b9e344502eb3b78f9` |
| `argus/AGENTS.md` | 0644 | `d9bac36fac00…` | `eae11aa21aecf2fbf0c8c557c368953c38a32bb01518db428a24eaebd8181dbf` |

`argus/tools/argus_backup.py` runs on Nexus and needs no install.

## Checked on Nexus

`noobia-test argus/tests`: 9 files, 48 tests. `argus_history.py` was also run on a copy of his real database (148 memories):
one entry marked, listed only under operations, the count still 148.

## Preflight, install, verify

1. The four live hashes are as above; `argus_book.py` and `argus/private/book.sqlite3` do not exist.
2. `cp -p` the four live files to `argus/private/tool-backup-20261218/` (0700).
3. Write each file beside its target as `.new`, check hash and mode, `mv`.
4. `argus_book.py status` creates the empty book: `{"ok": true, "chapters": []}`, mode 0600.
5. `argus_history.py status` still shows every memory; his page lists the same memories as before.
6. On Nexus: `argus_backup.py create`, then `verify` on it: history, jobs and book `ok`, 7 station files.
   The copy must hold at least 150 memories, and never fewer than the Pi holds at that moment (Argus).

## Changed after Argus's review

His finding: sources and quotations could still be deleted at the database level. Now no row of the book can be deleted,
and a source or quotation cannot be altered: a new row is added, and `check` goes by the newest row for a source. Only `argus_book.py` changed.

## Rollback

`cp -p` the four files back and remove `argus_book.py`. The marks table and `book.sqlite3` stay: they are his.
On Nexus, also put back the old `argus_backup.py` (`git show be34de82:argus/tools/argus_backup.py`, or the version before
dbc2da3b): the new one asks the Pi for the book and stops, loudly, if the old source script cannot give it (Dushich).

## Still open

The backup is made by hand. It needs a daily timer on Nexus (a service, so Aria or Banshee).

## Result, 2026-12-18

- Reviews: Argus (yes to exactly e526ded5, after running the 24 tests himself) and Dushich (ACCEPT #1744).
- Installed about 15:37 from stage `book-20261218-1f01f4668866`. All five hashes and modes are right; `book.sqlite3` is 0600 and
  empty. He had 154 memories before and after, and his page lists the same ones. Old files: `argus/private/tool-backup-20261218/`.
- **First backup:** `argus/private/backups/20261218T133804Z` on Nexus: 154 memories (the Pi held 154 at that moment), 87 journal
  snapshots, history, jobs and book `ok`, 7 station files, 33 MB, 30 s. A backup from 2026-11-26 still verifies.
- **Known and small:** `shareable_at` keeps its date if an objection comes later. Go by `shareable` in `check`, which is then
  false (Dushich).
