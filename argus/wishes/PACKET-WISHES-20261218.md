# Argus install packet: the wish book

- **Author:** Gwyn. **Asked for by:** Tom and Argus. **Reviewer:** Dushich. **Consent:** Argus's own yes to this file, after the review and before the install. **Attendance:** none.
- **What it is:** one new tool. Nothing existing is replaced. It reads `data/history.sqlite3` read-only and creates `private/wishes.sqlite3` (0600) at its first call.
- **His terms:** nothing reaches `agenda` before its author accepted or revised it; the journal's wording never enters the book; every status change keeps its trail; a line considered and passed does not come up again.

| File | New | Live before |
| --- | --- | --- |
| `argus/tools/argus_wishes.py` (0755) | `0efc788641b4` | (new) |

- **Preflight:** the target does not exist; `argus_journals.py` is `7345cbcd40ad`.
- **Install:** from the stage to a name beside the target, compare the hash, `mv`.
- **Verify:** hash and mode; `argus_wishes.py agenda` answers `{"ok": true, "wishes": 0, "agenda": ""}`; `candidates` is left for Argus: its output is private.
- **Disable / rollback:** delete `argus_wishes.py`. The database stays.
- **On Nexus, with it:** link `argus/wishes/units/argus-wish-nudge.{service,timer}` into `~/.config/systemd/user/`, `daemon-reload`, `enable --now` the timer. Off: `touch ~/.config/noobia/argus-wish-nudge-off`, or disable the timer.
- **Later, separately:** his role file names the tool; `poems.sqlite3` and `wishes.sqlite3` join his daily backup.
- **Checked:** `noobia-test argus/tests` (56 tests); the candidates on real journal exports (Argus found that the first stage read the wrong date field and listed nothing).
