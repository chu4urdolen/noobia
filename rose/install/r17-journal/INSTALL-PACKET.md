# R17: Rose's private journal

Status: candidate, **not installed**. Author: Banshee (Council #6, item 1c). Reviewer: Gwyn or Aria. Installs: Aria, **after Rose says yes**.

## What it gives Rose

The `rose_journal` tool backed by the shared `common/autonomy/journal_db.py`, storing her private date-indexed journal at `~/.local/state/rose-journal/journal.sqlite3` (`0700` dir, `0600` file):

- `add`, `list`, `days`, `condense` (joins entries of one day into a summary she writes, keeping originals forever in `entries_archive`), and `archived`.
- Private by default: nothing is exported or sent to Argus unless Rose chooses to share it.
- No service restart (`rose-chat` reads `calls/` each turn), no sudo, never touches `autonomy.disable`.

## Commands

```sh
P=rose/install/r17-journal/packet.sh
$P preflight    # reads only: checks Syra, no existing rose_journal or journal_db.py
$P install      # stages, py_compile + staged unit tests on Syra, installs tool + journal_db.py
$P verify       # checks sha256s, runs rose_journal.sh list, checks Tools().definitions()
$P rollback     # removes tool + journal_db.py; preserves ~/.local/state/rose-journal/
```
