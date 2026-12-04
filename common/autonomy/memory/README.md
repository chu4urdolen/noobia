# Memory and continuity (AUTONOMOUS_NOOBS.md section 7)

Every Noob has the same three kinds of persistent history, on their own machine:

| Part | File | Module |
| --- | --- | --- |
| Private date-indexed journal, for Argus | `journal.sqlite3` | `../journal_db.py`, `../tools/journal.py` |
| Personal notes (7.2) | `notes.db` (SQLite + FTS5) | `notes.py` |
| Rolling life story (7.3): Life so far + Yesterday | `lifestory.json` | `consolidate.py`, `boot.py` |
| Recall by meaning (7.2 "semantic search") | `memory.db` table `memory_vectors` | `semantic.py` |

**Recall by meaning.** `note_tool.py` `search` (and Lynx's `recall_memory`) embeds the
query and every note and journal entry with the Noob's *private* embedding service
(`services.embed`, else the Nexus/local `brain` tiers; never a cloud model), ranks by
cosine similarity fused with FTS5 word search, and drops weak matches. Vectors fill in
lazily; without Nexus it searches by words and says so. CLI on the Noob:
`python3 -m autonomy.memory.semantic stats|backfill|search QUERY`. Nexus's inference
proxy must allow `qwen3-embedding:0.6b` on `/v1/embeddings` (packet LNX-MEM2, Part 1).

## The life story at agent start

`boot.py` runs the whole 7.3 sequence: load the checkpoint, carry the previous
Yesterday's highlights into Life so far, summarize each completed day's notes
into the new Yesterday (oldest first), commit atomically, build the effective
description (AGENTS.md + Life so far + Yesterday, AGENTS.md untouched), and
leave a dated copy of the life story and that day's notes for Argus (never AGENTS.md
or the effective description). It never blocks a boot: without inference the
notes stay pending and the description is built from the last checkpoint.

## Plugging in a new Noob

1. Give them a notes database (`notes.py`) and a note tool.
2. Add a `memory` section to their profile, `/etc/noobia/noob.json`:

   ```json
   "memory": {
     "notes_db":   "/var/lib/noobia/memory/notes.db",
     "agents_md":  "/etc/noobia/AGENTS.md",
     "seed":       "I am <Name>, ...",
     "brain":      "/etc/<noob>/brain.json"
   }
   ```

   `life_story`, `journal`, `effective`, and `argus_outbox` default to the
   notes folder. `brain` lists inference backends; only the `nexus` and
   `local` tiers are used, so personal notes never reach a cloud model.
3. Start `python3 -m autonomy.memory.boot --follow` beside their agent (it
   runs at start and after every local midnight), and have the agent read
   the `effective` file as its instructions, falling back to its built-in text.
4. Tell the Nexus web page where their memory lives (`noob_profile.py`), so
   `/noob/<name>` shows it while they are online.

Lynx is the first: `lynx/tools/memory/` holds her install packet (LNX-LS1)
as the worked example. For a remote Noob, pass the memory directory and SSH
connection explicitly: `consolidate.py status --dir PATH --name NAME
--ssh-target USER@HOST --ssh-port PORT --identity-file KEY`. No shared module
contains a device address, key path, or identity seed.

Tests: `python3 -m unittest discover -s common/autonomy/memory -p 'test_*.py'`.
