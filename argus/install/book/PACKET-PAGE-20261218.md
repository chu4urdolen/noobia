# Argus install packet: the book page, the book of poems, and no limit on messages

- **Author:** Gwyn. **Asked for by:** Tom. **Reviewer:** Dushich. **Consent:** Argus's own yes to these files, after the review and before the install. **Attendance:** none.
- **What changes for him:** `argus_poems.py` (new, his book of poems); `argus_book.py withdraw`; `argus_web_records.py --book` (released
  chapters only, on his terms); page chat and `forge-say` take messages of any length (Principle 11); his role file describes the poem
  relay (Tom's wish). `argus_book.py` adds one table, `withdrawals`, at its next call; nothing existing changes.
- **Files** (`MANIFEST-PAGE.json`), with what must be live before:

| File | New | Live before |
| --- | --- | --- |
| `argus/tools/argus_poems.py` | `f65f2484b71d` | (new) |
| `argus/tools/argus_book.py` | `6f92d29e0af6` | a71b93c0e3cb |
| `argus/tools/argus_web_records.py` | `f04c574f1b25` | 5b749e1e047a |
| `argus/tools/argus_web_chat.py` | `b00b27401567` | 683231d711dc |
| `argus/AGENTS.md` | `d860869392ac` | eae11aa21aec |
| `common/forge_talk/forge_outbox.py` | `34abe9cfc9b7` | 96a020ee4829 at ~/.local/bin/forge-say |

- **Install:** each file to `/noobia/<path>`; `forge_outbox.py` to `~/.local/bin/forge-say` (0755). First `cp -p` the old ones to
  `private/tool-backup-20261218/page/`; write beside the target, compare the hash, `mv`.
- **Verify:** hashes and modes; `argus_web_records.py --book`, `argus_poems.py list`, `forge-say --who`, `argus_book.py check 1`; the page opens.
- **Disable / rollback:** `cp -p` the old files back; delete `argus_poems.py`. The databases stay.
- **Checked:** `noobia-test argus/tests` (51 tests), `common/forge_talk` (62), `common/nexus_web` (54); the page in a browser with sample text.
