# Argus mysticism register: install packet

Scope: Argus Pi only. Adds one empty table to the existing private history
database and installs the local command and updated instructions. Existing
journal and history content is not interpreted or deleted. No service is
restarted.

| Source in `/noobia` | SHA-256 | Pi mode |
| --- | --- | --- |
| `argus/tools/argus_history.py` | `01af361d22f135845adfa422a674810ee88a1d3b95b5e38e3f97b1b6aa61b658` | 775 (existing) |
| `argus/tools/argus_mysticism.py` | `19415de48851188f814382bde3c6a02046e61a3d448309b5e630ee9903a717a5` | 755 |
| `argus/tools/argus_web_records.py` | `602e0f97b4ea4d817e8742e48e5958ec9aec7f47d9042892214c06175fb9386f` | 664 (existing) |
| `argus/AGENTS.md` | `34eac05b455d895436dcca2393e72e78f014319db0eebab9ae0c7433e07c2b9c` | 664 (existing) |
| `argus/HISTORIAN.md` | `163653624d0892cb7da78c20cfaf01aa7b130492ab7f05f5dc66d75674c96f67` | 664 (existing) |

Preflight: confirm `ssh argus` reaches the intended Pi, history database
`PRAGMA integrity_check` is `ok`, schema version is 2, the `mysticism` table is
absent, and enough space remains. Run the Argus history tests on Nexus and
check source hashes against the manifest. Record the existing Pi file hashes.

Install: create a dated, mode 700 backup in `/noobia/argus/private/` on the Pi
with the existing files and a consistent SQLite backup of
`data/history.sqlite3`. Copy the five checked sources to a temporary directory
on the Pi, verify hashes again, then atomically replace destination files with
their existing ownership and listed modes. Run
`python3 /noobia/argus/tools/argus_history.py init` to create the table.

Verify: `PRAGMA user_version` is 3, `PRAGMA integrity_check` is `ok`,
`SELECT count(*) FROM mysticism` is 0, and all prior table row counts match
preflight. `argus_mysticism.py list` returns `[]`. Repeat `init` and confirm
the table stays empty. The page records command also returns successfully.
No test evidence is inserted into the live database.

Disable: stop using `argus_mysticism.py`; no service or background task uses
the table. Rollback: restore the files from the dated backup. If the
database schema itself must be reverted, restore the consistent SQLite backup
first, only after confirming no later writes must be kept. Preserve the newer
database for investigation; do not delete it. Attendance: Aria installs after
independent review by Dushich or another Noob.
