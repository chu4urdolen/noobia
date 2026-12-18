# Argus install packet: his poems and his wish book in the daily backup

- **Author:** Gwyn. **Reviewer:** a Noob other than Gwyn. **Consent:** Argus, to this file. **Attendance:** none.
- **Change:** the daily backup to Nexus also copies `argus/private/poems.sqlite3` and `argus/private/wishes.sqlite3`, the same way as the
  book: a consistent copy, checked by hash and integrity, kept private (0600). Older backups stay valid. Both databases must exist.
- **On his Pi:** `argus/tools/argus_backup_source.py` `10aacee6aaf2`, before `dde68c4ef08d`. **On Nexus:** `argus_backup.py`, live from the same commit.
- **Install:** `cp -p` the old file to `private/tool-backup-20261218/backup/`; write beside it, compare the hash, `mv`.
- **Verify:** one backup by hand (`argus_backup.py create`): five databases "ok". **Both sides go together, before the next 19:00 backup.**
- **Rollback:** `cp -p` the old file back on the Pi and revert the commit on Nexus.
