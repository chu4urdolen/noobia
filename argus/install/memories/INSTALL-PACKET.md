# Argus authored memories: install packet

Scope: Argus Pi. Add an authored `memories` table to the existing historian DB,
copy the two dated daily reports into it, and update Argus's instructions.
The originals remain in `argus/history/`. No service on the Pi is restarted.

| Source in `/noobia` | SHA-256 | Pi mode |
| --- | --- | --- |
| `argus/tools/argus_history.py` | `44ae85ad528b72bad3854c67b46755eb46e19ac7ed461bac4c198ed094ccebe3` | 775 (existing) |
| `argus/AGENTS.md` | `d9bac36fac0018e515f4042939cbcc066688a6187dabc2bb502bd961dc90d0cf` | 664 (existing) |
| `common/AGENTS.md` | `303c6c4efde8e31fe0342e7249fdbb7a8ce85d5119b8c46940bcf4eb15807528` | 664 (existing) |

Preflight: confirm `ssh argus` reaches the intended Pi, SQLite integrity is
`ok`, schema version is 3, and record counts of all existing tables. Check
all source hashes, free space, and the two dated reports. Exclude journals,
the private wishlist, and all other Markdown files.

Install: create a dated mode 700 backup in `/noobia/argus/private/` on the Pi
with the existing three files and a consistent SQLite backup of
`data/history.sqlite3`. Copy the three checked files to a temporary directory
on the Pi, verify hashes again, then atomically replace their destinations,
preserving ownership and modes. Run `argus_history.py init`, followed by
`argus_history.py import-memory-reports`.

Verify: schema version 4, integrity `ok`, existing table counts unchanged,
exactly two imported wall-visible memories, correct titles and dates,
`memory-list --wall-only` excludes private entries, and a second import adds
nothing. Confirm source reports still exist. After the separate Nexus wall
code is deployed and `nexus_web.service` restarted, its API and the refreshed
kiosk must show authored memories rather than ledger excerpts.

Disable: omit `--wall` from future `memory-add` invocations; private entries
will remain in the DB and never reach the wall. Rollback: restore the old
`argus_history.py` and the schema-3 database backup together because the old
code rejects schema 4. Preserve the newer DB first and account for writes
since backup before restoring; restore the two instruction files as needed.
Attendance: Aria installs after independent review by Dushich or another Noob.
