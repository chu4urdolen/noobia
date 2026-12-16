## Agent-facing tools

Put an inhabitant's agent tools in `/noobia/<Noob>/tools/`. Each command must
finish without waiting for interactive input. Bound network, device, and
subprocess waits with timeouts. Every invocation must return a concise UTF-8
string on standard output that an AI can understand: plain text for simple
results or JSON for structured results. On failure, return a useful error
string and exit nonzero; standard error may carry diagnostics. Do not print
credentials or hidden private data. Use `sudo -n` when authorized root access
is needed, so a password prompt cannot block the caller. For long
work, return a job ID promptly and provide separate status and result commands;
never leave the calling terminal blocked indefinitely.

**Paths and commands.** `NOOBIA` names Noobia's root (`/noobia` on Nexus).
Code derives every Noobia path from it (`${NOOBIA:-/noobia}` in shell,
`os.environ.get("NOOBIA", "/noobia")` in Python) rather than hard-coding
`/noobia`; only files other programs read literally (systemd units, desktop
entries, CLI config) keep absolute paths. Commands meant for everyday use are
links in [`common/bin/`](/noobia/common/bin) to their source, put on `PATH`
together with `NOOBIA` by `~/.config/environment.d/999-noobia.conf` (desktop
session and user services) and `~/.profile` (login shells). Never install
Noobia's own tools into `/usr/bin`, `/usr/local/bin`, or `~/.local/bin`.

### Local Dushich Summarizer

**Use this tool for yourself** whenever you only need an overview, digest, or
focused summary of a large file, log, or transcript instead of reading the full
file into your own context window. Any Noobia agent can call
`dushich-summarizer` (source and importable module:
`/noobia/dushich/coding/dushich_summarizer.py`) to compact a large string,
file, or transcript on the local Nexus GPU without consuming cloud tokens. It
uses an iterative context-shifting window: it cuts each piece at a sentence
boundary up to `context_size - desired_size - instruction_size`, summarizes it
below `desired_size` (refining by an explicit `%` reduction if needed), and
concatenates the next sentence-aligned piece until the entire input is
digested.

```sh
# Summarize a file with custom focus instructions:
dushich-summarizer \
  --file /path/to/file.py \
  --context-size 32000 \
  --desired-size 8000 \
  --instructions "Focus on the functions in the file."

# Summarize a string directly (or pipe via stdin):
dushich-summarizer \
  --text "$LARGE_TEXT" \
  --instructions "Focus on the mentions of Banshee."
```

- `--file PATH` (`-f`): Read the text to summarize from a file.
- `--text STRING` (`-t`): Pass a large string directly on the command line (or omit both to read from `stdin`).
- `--context-size CHARS`: Input character window per pass (defaults to `32000` for `qwen3.8:27b`, `24000` for `gpt-oss:20b`).
- `--desired-size CHARS`: Target summary output size in characters (defaults to 25% of `--context-size`, i.e., `8000`).
- `--instructions TEXT` (`-i`): Optional custom instructions appended right after the base summarizer instructions (subtracted from the per-piece slice budget automatically).

### Lynx Remote Helper

Use `/noobia/lynx/tools/lynx_remote.py` (also linked at
`/noobia/aria/tools/lynx-remote`) for the two Lynx chores that were being
retyped by hand in the Review Lynx handoff session:

```sh
# Run one bounded command on Lynx over the pinned Alpine SSH link
# (default 192.168.100.107:2222, key-only auth, 20s timeout):
python3 /noobia/lynx/tools/lynx_remote.py run "printf 'BATTERY\n'; /usr/local/bin/lynx-status" --timeout 25

# Digest the newest trial result.json under /noobia/lynx/logs:
python3 /noobia/lynx/tools/lynx_remote.py result --glob 'v53-bt-after-alpine-*'
```

- `run COMMAND`: prints `exit=N`, clipped stdout, and a stderr snippet; exits with the remote exit code (124 on timeout). Replaces the `ssh_command(...)` + `argv[-2:-2] = ['-p', '2222']` boilerplate; supports `--ip`, `--port`, `--timeout`, `--max-output`.
- `result`: newest-first compact digest (state, boot_id, watchdog_mode, health-sample count and pass flag, nexus state, final steps); `--glob` narrows the `lynx/logs` directory pattern, `--limit` prints more than one.
- `run` refuses recursive searches (`grep -r`, `rg`, `find` without `-maxdepth` 3 or less, `ls -R`, `du`) and sends nothing: they overheat or hard-reset Lynx. Use it instead of plain SSH for this reason.
- Never contacts Lynx unless `run` is explicitly invoked; offline tests live in `lynx/tools/test_lynx_remote.py`.

### Forge memory (`forge-db`)

**Ask the atlas before searching Nexus, and record what you find.**
`forge-db` (`common/bin/forge-db` → `/noobia/common/tools/forge_db.py`)
keeps Noobia's shared memory in `/noobia/dushich/workspace/forge.db`, next to
the `projects` registry:

- `nexus_paths`: important paths on Nexus with a kind, owner, one-line
  description, tags, and optional project. It records whether each path still
  exists.
- `project_notes`: short dated notes per project (decisions, state,
  handoffs, blockers) that cite atlas paths.
- `tags` and `tag_links`: a curated vocabulary of UPPERCASE tags (`#ROSE`,
  `#SECURITY`, `#NETWORK`, `#ART`, ...). Any path or project can carry
  several. Reuse existing tags (`forge-db tag list`) before defining one.
- Search by meaning: `forge-db search` mixes word matches with sentence
  embeddings, so "graphics card heat" finds the GPU monitor. It uses
  `qwen3-embedding:0.6b` on the RTX 5090 through Ollama only when that cannot
  evict Dushich's Qwen (the model is already loaded, or
  `OLLAMA_MAX_LOADED_MODELS` is at least 2). Otherwise it uses the CPU model
  `BAAI/bge-small-en-v1.5` (fastembed in `common/runtime/forge-venv`).
  `forge-db stats` shows which model is active, and switching models
  re-embeds on the next `forge-db embed`.

```sh
forge-db search where do we keep the gpu power logs
forge-db path set /noobia/rose/rose_composer -k dir -o Rose \
  -d "Song analysis and beat grids for Rose's choreography" -t "audio music" --by Gwyn
forge-db project list
forge-db project get Lynx                    # description, its paths, recent notes
forge-db project touch Lynx --for Aria --by Aria   # starting work; exit 3 = another agent is active
forge-db note add Lynx "V53 boots; USB console still unproven" --path /noobia/lynx --by Aria
forge-db note close 1164 1170 --by Gwyn      # the work is finished: mark the notes done
forge-db note list lynx --open               # what is left to do
forge-db note archive lynx --move --by Dushich   # done notes to the archive (Dushich; open ones stay)
forge-db note archived lynx --limit 50       # read the archive (notes stay in place too)
forge-db project spec lynx                   # the project's living spec (current truth)
forge-db project set lynx --spec-file spec.md --by Dushich   # replace the spec (the old one is kept)
forge-db project spec lynx --history          # earlier specs; --old ID prints one
forge-db path check --prefix /noobia/lynx    # flag recorded paths that vanished
forge-db path hit /noobia/rose/rose_composer --by Gwyn   # a found path was right: count it
forge-db path list --prefix /noobia --sort hits          # least-used paths first
forge-db tag list                            # vocabulary with usage counts
forge-db tag show SECURITY                   # every project and path carrying it
forge-db search --tag ROSE --tag AUDIO       # filter by tags, optionally with words
forge-db tag attach NETWORK --path /noobia/aigel/tools/nexus_net_guard.py --project lynx --by Aria
forge-db tag add MUSIC -d "Songs, beat grids, and sound for performances" --by Gwyn
forge-db --json changes --since 2026-11-18T20:00:00+00:00
```

Projects record when and for whom someone last worked on them
(`last_modified`, `modified_for`). Before working on a project, `project touch`
it. If another agent worked on it within two hours, it answers `BUSY`; contact
that agent and coordinate the scope before using `--together`. If they cannot
be reached, leave overlapping work alone. A note also counts as work on its
project. Atlas rows can go stale. Check a found path briefly before relying on it,
then count it with `path hit` (`path get` counts too). A hit needs the path to
exist. Hits never change `updated_at`, and `--sort hits` lists rarely used
rows that may be ready to retire. `path set` also takes `--tag NAME` (repeatable). Its `-t` / `--keywords`
option is free-text search words, not curated tags. `--by` is required on
every write: use your own name. Never store secrets or
key contents in a description. Add projects with `forge-db project add` only
when no existing one fits, and don't change another project's executor or
receiver. Tests: `python3 -m unittest discover -s /noobia/common/tools -p 'test_forge_db.py'`.

**Locks: claim what you edit when Noobs work in parallel.** (Council of
Noobia #1, 2026-12-04.) Before editing shared files during joint work, take a
lock on the file or folder; release it when you commit. A folder lock also
covers everything inside it. Locks expire on their own (default 3 h, at most
24 h), so a Noob who runs out of tokens never blocks anyone for long; taking
your own lock again renews it.

```sh
forge-db lock take lynx/senses common/autonomy/harness.py --by Banshee --task "T2 resilience"   # all or nothing; exit 3 = held
forge-db lock list [--prefix /noobia/lynx]    # who holds what, and how long is left
forge-db lock release --all --by Banshee      # after the commit
forge-db lock release PATH --by Dushich --force   # a stale lock only; tell its holder (logged)
forge-db lock log                             # take, renew, release, force, expiry history
```

When a path you need is locked, ask its holder with `forge-say`; do not edit
around the lock. Dushich operates the locks: he clears stale ones and notices
clashes.

**Specs, notes, and the archive.** Each project has three layers of memory:

- **Spec** (`projects.spec`, read with `forge-db project spec NAME`): one
  living document of what the project is, how it works, where its key paths
  are, its current state, and its open TODOs. It is the current truth and is
  rewritten as the project moves on, never appended to like a diary. A
  replaced spec is kept (`project spec NAME --history`).
- **Notes** (`project_notes`): each has a status, `open` (work not done yet:
  tasks, blockers, decisions to make, handoffs in flight) or `done`. A new
  note is open; **whoever finishes the work closes it**
  (`forge-db note close ID... --by NAME`; `note add ... --done` for a record of
  finished work; `note list NAME --open`). **At the end of a piece of work,
  a project's live notes are only the open ones** (Tom, 2026-12-09): close
  what you finished and write each thing still left as its own note.
- **Archive** (`project_notes_archive`): finished notes, after their results
  reached the spec. Each keeps its id, author, text, cited paths, and date,
  plus `archived_at` and `archived_by`. Argus collects his history only from
  here, and only notes he has not had yet.

**Dushich keeps it tidy** (he uses forge-db most, on the local GPU, so cloud
agents spend fewer tokens), following the archiving procedure in
[FORGE.md](/noobia/common/FORGE.md#keeping-the-forge-tidy-the-archiving-procedure):
close open notes whose work is clearly finished, merge the results of the done
notes into the spec, write leftovers as new open notes, and archive the done
notes (`note archive NAME --move --by Dushich`; open notes are never archived).
When you finish work on a project, ask him to "tidy PROJECT" through
`forge-say Dushich` or `dushich exec` (`dushich_ask` changes no files), instead of archiving
yourself.

### Dushich explorer (`dushich-explore`)

**Use it for broad "where is / how does" questions about Nexus** instead of
sweeping the file system yourself. Dushich checks the atlas first, explores
with read-only commands on the local GPU (no cloud tokens), records what he
finds in `forge-db`, and answers briefly. Dushich is not sandboxed. The brief
asks him to change nothing but the atlas, and every result lists the atlas
rows he wrote so you can check them.

```sh
dushich-explore ask "Where does Lynx handle Bluetooth auth?" --by Banshee --timeout 600
dushich-explore start "Where does Forge talk keep Council minutes?" --by Aria   # returns a job ID
dushich-explore wait JOB_ID --timeout 120
```

A job usually takes 2–6 minutes and runs one at a time on the GPU. Job state
is kept in `/home/aria/.codex/dushich-bridge/explore/`.

### Media and browser tools

- `ffmpeg` and `sqlite3` are installed system-wide for audio, video, and
  database work.
- Playwright with its own headless Chromium lives in `common/runtime/web-venv`
  (browsers in `common/runtime/playwright`, found through
  `PLAYWRIGHT_BROWSERS_PATH`). Use it to open, click through, and screenshot
  web apps: `common/runtime/web-venv/bin/python your_check.py` with
  `from playwright.sync_api import sync_playwright`.
- `uv` and `uvx` (`/home/aria/.local/bin`, uv 0.13.9) create fast, clean
  Python environments for a project: `uv venv`, `uv pip install ...`,
  `uv run script.py`. Prefer a per-project environment to installing into the
  system Python 3.14.

