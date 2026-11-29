# Rose's memory (backlog R07)

First step: the `rose_note` tool (`../calls/rose_note.sh` + `.json`). Rose
chooses what to remember (`remember`), finds it again by words (`search`),
and lists the newest notes (`recent`). Notes survive restarts.

- Code: `rose_notes.py`, on the shared `common/autonomy/memory/notes.py`
  (SQLite + FTS5). Search queries are reduced to plain words, so FTS syntax
  in a query cannot fail or inject.
- Storage on Syra: `~/.local/state/rose-memory/notes.db` (0600, folder 0700).
  Original text is kept as written.
- Tests: `python3 -m unittest discover -s /noobia/rose/memory -p 'test_*.py'`
  (7, including discovery, `--help`, schema and execution through the
  chatbot's real `core.Tools`).

Not installed. It needs `common/autonomy` on Syra (as the R04 senses do).
Once installed it is Rose's 31st tool, picked up on her next turn.

Still to do for R07: meaning search (embeddings), conversation history kept
apart from notes, `JOURNAL.md` for Argus, and the daily "Life so far +
Yesterday" consolidation. The shared `lifestory.py` starts from Lynx's
biography text, so Rose's needs her own seed, with sources that Tom and
Rose approve.
