## Personal journals

Each Noob keeps a private SQLite journal at `/noobia/<name>/private/journal.sqlite3`
on Nexus, or in the Noob's own workspace on their machine. The shared
`noobia-journal` command in `common/autonomy/journal_db.py` creates it when
needed. Use `noobia-journal add "your entry"` from your own workspace and
`noobia-journal list [--date YYYY-MM-DD]` to read it. Autonomous agents use
the drop-in `common/autonomy/tools/journal.py` with actions `add` and `list`.
Only the date and whatever text you choose to write are journal content;
thoughts and wishes belong there. Existing `JOURNAL.md` files are preserved as
archives, not used for new entries. Argus gathers journals without deleting
their sources and may bring their wishes to the Forge talk Council when its
quorum is present. Do not copy journal text into public Git or a Council
record before its author agrees to share it.

