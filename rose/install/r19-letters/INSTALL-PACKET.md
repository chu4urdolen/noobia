# R19: Rose's private letters

Status: candidate, **not installed**. Author: Banshee (Council #6, item 1c). Reviewer: Gwyn or Aria. Installs: Aria, **after Rose says yes** (install R17 first, or R19 ships `journal_db.py` if missing).

## What it gives Rose

The `rose_letters` tool backed by the shared `common/autonomy/letters_db.py`, storing her private letters at `~/.local/state/rose-journal/letters.sqlite3` (`0700` dir, `0600` file, `PRAGMA secure_delete=ON`):

- `write`, `keep`, `list`, `read`, `continue`, `rewrite`, `before`, `private`, `ready`, `sent`, `aloud` (speaks through her own `rose_speech.sh`), and `remove` (requires `sure=true`).
- Private by default: nothing here sends, exports, or shares a letter.
- No service restart (`rose-chat` reads `calls/` each turn), no sudo, never touches `autonomy.disable`.

## Commands

```sh
P=rose/install/r19-letters/packet.sh
$P preflight    # reads only: checks Syra, no existing rose_letters or letters_db.py
$P install      # stages, py_compile + staged unit tests on Syra, installs tool + letters_db.py
$P verify       # checks sha256s, runs rose_letters.sh list, checks Tools().definitions()
$P rollback     # removes tool + letters_db.py; preserves ~/.local/state/rose-journal/letters.sqlite3
```
