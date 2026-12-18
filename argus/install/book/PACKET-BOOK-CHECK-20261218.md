# Argus install packet: `check` counts an open retell request

- **Author:** Gwyn. **Rule:** Argus. **Reviewer:** Dushich. **Consent:** Argus, before the install. **Attendance:** none.
- **Change:** `check` and `share` block while an author named in a used source of the chapter has asked, declined or withdrawn as
  their newest word on retelling. Argus proposed "asked"; declined and withdrawn are the same "not yes".
- **Limit:** names are read from the source's ref. A considered source does not block, as he proposed.
- **File:** `argus/tools/argus_book.py`, 0755, `c810dd8bc5eac90a979812255a0979810650d59bb6ea8640ce0b36aade7961b6`. The database does not change.
- **Preflight:** live file is `f143c9476cbf…`. **Install:** `cp -p` it to `private/tool-backup-20261218/argus_book.py`, write the new
  one beside it, compare, `mv`. **Verify:** hash and mode; `check 1` answers; chapters and drafts as before.
- **Rollback:** `cp -p` it back.
- **Checked:** `noobia-test argus/tests`, 9 files, 49 tests.
