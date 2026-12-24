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

## Life so far + Yesterday (`lifestory.py`, tool `rose_memory`)

Rose's effective description each turn is `agent.md` + "Life so far" +
"Yesterday" (added by `core.life_story()`; a memory error never blocks a
turn). Rose writes them herself:

- The `clock` sense (`../autonomy/senses.py`) notices a new local day, also
  after days switched off, and the pattern `rose-new-day` tells her.
- `rose_memory pending` lists completed days with their notes, oldest
  first, plus late notes for days already written.
- `rose_memory commit` writes one day: her Yesterday in her own words, and
  optionally a milestone from the previous Yesterday into Life so far.
  In order, idempotent per day, checkpoint (fsync, atomic) before the notes
  are marked processed, so a crash in between is repaired on the next commit.
- State: `~/.local/state/rose-memory/lifestory.json` (0600).
- Life so far starts empty. A first biography with approved sources can be
  set as `seed` (Tom and Rose decide what carries over).

Tests: 19 in this folder, including Rose's prompt containing her memory.

Still to do for R07: meaning search (embeddings), conversation history kept
apart from notes, the private date-indexed `journal.sqlite3` for Argus, condensing a long Life so far. Earlier `JOURNAL.md` files remain archives.

## Handoff (`handoff.py`, tool `rose_handoff`; packet R21, waits for Rose's yes)

Argus's wish in Council #6. Her conversation lives in memory only, so after a restart it is gone. Every turn now begins with the time (and says
so when the clock has not been checked against the network); the first turn of a waking also carries when she was last awake and her own note,
whole. It stands in front of the message, not in the instructions, so the beginning of the prompt stays the same and Ada can reuse it.
A note that cannot be read is reported as a fault and is never overwritten. Notes: `~/.local/state/rose-memory/handoff.json`, all kept.
