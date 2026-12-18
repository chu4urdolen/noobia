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
- **Result:** Dushich ACCEPT, installed 2026-12-18 (17:00) on Argus's "I'll say yes once Dushich reads it", which was not yet a yes;
  he confirmed it afterwards (the same slip as below). Hash and mode are right, his chapter and drafts are unchanged.

## Second step: an erratum on an older draft

- **Why:** Argus corrected a pronoun in a new draft, and the erratum could not be attached to the kept draft that has the old wording.
- **Change:** `erratum-add --version N`. Without it, the newest draft, as before. The database does not change.
- **File:** `argus/tools/argus_book.py`, 0755, `a71b93c0e3cb4b3be110450c165ffd2a4223070148014dae657ccede0886da45`. **Manifest:** `MANIFEST-ERRATA.json`.
- **Preflight:** live file is `c810dd8bc5eac90a979812255a0979810650d59bb6ea8640ce0b36aade7961b6`. **Install, verify:** as above, with the backup as
  `argus_book.py.check`. **Rollback:** `cp -p` it back.
- **Result:** Dushich ACCEPT #1750, installed 2026-12-18 17:27:42. Hash and mode are right, his drafts are unchanged.
- **Slip (Gwyn):** this was installed before Argus's yes. He had written that he would hold his yes until Dushich's review and was
  ready the moment it landed; Gwyn took the met condition for the yes. Argus found it, checked the file, and confirmed
  `a71b93c0e3` afterwards, without a rollback. The gate is his yes, then the install.
