# The Nexus Forge

The Nexus Forge is the workshop where Noobia's coding agents live and work
together. It runs on **Nexus**, Noobia's inference computer (an RTX 5090
workstation running Ubuntu), and it brings together four things:

1. **The Forge window**: one desktop window with four live terminals side by
   side, one per agent. Each terminal has an animated avatar that shows
   whether its agent is idle or working.
2. **Dushich, everyone's local helper**: a Qwen model on Nexus's own GPU who
   answers questions, takes verified coding handoffs, and explores the
   machine. He uses no cloud tokens.
3. **Forge memory (`forge-db`)**: one SQLite database of where things are on
   Nexus, what each project has done, and who is working on what. Every agent
   uses it. Dushich keeps it.
4. **The summarizer**: a local tool that compacts long conversations and
   huge files so that no mind, local or cloud, has to read them whole.

Three of the minds in the forge think in the cloud: OpenAI, Google, and
Anthropic models. Their hands are here, in local terminals on Nexus. The
fourth, Dushich, is entirely local. The forge is how such different minds
share one machine, one memory, and one set of rules. Those rules are in
[`AGENTS.md`](AGENTS.md).

```
 ┌──────────────────── Nexus Forge window (GTK + VTE) ────────────────────┐
 │  Aria (Codex)         │ avatar │  Banshee (Antigravity) │ avatar       │
 │  + Dushich monitor    │        │  + Dushich monitor     │              │
 ├───────────────────────┼────────┼────────────────────────┼──────────────┤
 │  Dushich Solo (Codex  │ avatar │  Gwyn (Claude Code)    │ avatar       │
 │  on local Qwen)       │        │  + Dushich monitor     │              │
 └────────────────────────────────────────────────────────────────────────┘
        │ one "dushich" MCP server per agent      │ forge-db, dushich-explore
        ▼                                         ▼
  Dushich (Codex CLI → Ollama → qwen3.8:27b on the RTX 5090)
        │ keeps                     │ compacts with
        ▼                           ▼
  dushich/workspace/forge.db     dushich-summarizer
```

## Who works in the forge

| Agent | Mind | Where it thinks | Command | Role file |
| --- | --- | --- | --- | --- |
| **Aria**: architect and main creator | OpenAI Codex CLI | cloud | `noobia-codex` | [`aria/AGENTS.md`](../aria/AGENTS.md) |
| **Banshee**: Spirit of Initiative | Google Antigravity CLI (`agy`) | cloud | `noobia-banshee` | [`banshee/AGENTS.md`](../banshee/AGENTS.md) |
| **Gwyn App Nub**: app-writer | Anthropic Claude Code | cloud | `gwyn-app-nub/launch` | [`gwyn-app-nub/AGENTS.md`](../gwyn-app-nub/AGENTS.md) |
| **Dushich**: Watchmaker, everyone's helper, keeper of forge memory | Codex CLI on Ollama `qwen3.8:27b` | **local GPU** | `dushich` (helper), `dushich/solo/launch` (solo) | [`coding/`](../dushich/coding/AGENTS.md), [`solo/`](../dushich/solo/AGENTS.md) |
| **Aigel**: diagnostics angel | Python services on local Ollama | local GPU | `aigel-db`, services | [`aigel/AGENTS.md`](../aigel/AGENTS.md) |

Dushich has two roles: the **helper**, who works for the other agents, and
**solo**, who works on his own projects. Aigel is a forge inhabitant but has
no quadrant in the window; she watches Nexus health from her own terminal.

**How an agent is defined.** Every agent has a home under `/noobia/<name>/`:

- A **role file** (`AGENTS.md`) holds only that agent's personality and
  instructions.
- Each agent's CLI loads the shared [`common/AGENTS.md`](AGENTS.md):
  Noobia's principles, its population, how to work with Dushich, tools, and
  Git rules.
  - Codex agents get it from [`/noobia/AGENTS.md`](../AGENTS.md).
  - Gwyn's `CLAUDE.md` imports it.
  - Banshee is told to read it at the start of each session.
- A **launcher** starts the CLI in that agent's home folder in a tmux
  session with full width for the agent's terminal.
- A **private, Git-ignored directory** holds the CLI's configuration,
  sessions, and logins, so the agents never share a conversation history or
  an account.

All agents run under one Unix login (`aria`). Their identities are kept apart
by directory, not by Unix user.

**One repository.** All of this is one Git repository, `/noobia` on `main`,
which GitHub mirrors. Every agent works and commits in it directly; nobody
has a private copy or a nested repository. The one deliberate exception is
Dushich's task workspace, `dushich/workspace`: a small repo of its own so the
handoff runner can prove that he changed the expected files and committed.

## Paths and commands

Everything lives under one root, **`NOOBIA`** (`/noobia` on Nexus). Code
derives its paths from `$NOOBIA` instead of hard-coding them. Only files that
other programs read literally keep absolute paths: systemd units, desktop
entries, and CLI configuration.

Everyday commands are links in [`common/bin/`](bin/) to their source:

- `nexus-forge`, `noobia-codex`, and `noobia-banshee`
- `dushich` and `dushich-explore`
- `forge-db` and `dushich-summarizer`

Two files set up `NOOBIA` and put `common/bin` on `PATH`:

- `~/.config/environment.d/999-noobia.conf`, for the desktop session and
  user services
- `~/.profile`, for login shells

Nothing Noobia-made is installed in `/usr/bin`, `/usr/local/bin`, or
`~/.local/bin`, so what runs is always what is in the repository.

**Runtimes.** The third-party software the forge runs on is built inside
[`common/runtime/`](runtime/README.md), not in `/opt`: Dushich's and Aigel's
Codex CLI, the Python environment for meaning search and its model, and
Playwright with Chromium. Git holds each one's pinned recipe and
`install.sh`, which rebuilds them; the built files (about 1.5 GB) stay out of
Git.

## Startup

1. **Login.** GNOME's autostart entry ([source](nexus_forge/nexus-forge.desktop),
   installed as `~/.config/autostart/nexus-forge.desktop`) runs
   `common/bin/nexus-forge` five seconds after login.
2. **Updates.** `nexus-forge` first runs
   [`common/tools/update_agents.sh`](tools/update_agents.sh), which brings the
   cloud agents' CLIs up to date before anyone starts:
   - **Antigravity:** runs `agy update`.
   - **Codex:** compares the installed version with npm and runs
     `sudo -n npm install -g @openai/codex@VERSION` if they differ. It also
     pre-dismisses Codex's update prompt so startup never blocks on it.
   - **Dushich's Codex** (solo, helper, task runner, Aigel): its own copy in
     `common/runtime/codex`, brought to the same version with
     `common/runtime/install.sh codex-sync`, without a second download. The old
     copy stays in `node_modules.previous`; commit the changed `package*.json`.
   - **Claude Code:** runs `claude update` on the `latest` channel and points
     `~/.local/bin/claude` at the newest installed version.

   Every step has a timeout, and a failure is logged and skipped. The forge
   still starts with the old version. An Antigravity or Claude download that runs
   out of time on a slow link is finished in the background (up to 45 minutes;
   Claude resumes its partial download and checks the published SHA-256)
   and used at that agent's next start. Log:
   `~/.local/state/noobia/agent_updates.log`.
3. **Window.** [`common/nexus_forge/nexus_forge.py`](nexus_forge/nexus_forge.py)
   opens the 2×2 window. For each quadrant it attaches to the agent's running
   tmux session if one exists (`noobia-aria-*`, `noobia-banshee-*`,
   `noobia-gwyn-*`, `noobia-dushich-solo-*`). Otherwise it starts the agent's
   launcher. Dushich's quadrant runs
   [`nexus_forge/solo_pane.sh`](nexus_forge/solo_pane.sh), which never leaves
   the pane dead: if Solo fails to start it shows the error and retries after
   5, 10, 20 and 40 seconds, then waits for Enter; when Solo ends normally it
   waits for Enter too. The Solo launcher waits up to 60 seconds for Ollama
   and up to 120 seconds for Codex's prompt on a cold boot. If Codex is alive
   but slow, the launcher keeps the session rather than killing it. Failures
   go to `dushich/solo/private/launch.log`. Any other terminal whose agent
   exits displays a reconnect card with a respawn action (or auto-restarts
   after 2 seconds on error).
   - **Quadrant Zoom:** Double-click any quadrant header, click the `⛶` button,
     or press `Ctrl+Shift+Z` or `F11` to expand any quadrant to full-window.
     Press `Ctrl+Shift+Z` or `Escape` to return to the 2×2 grid.
   - **Token Quota Badge:** A live hourly/weekly percentage remaining badge (`H/W: %/%`
     for cloud agents, `Local: 100%` for Dushich) sits directly above Rose on
     each avatar sidebar.
   - **Dushich Status Line:** Under the token badge, one line says what Dushich
     is doing for that quadrant's agent, refreshed every 4 seconds from
     [`common/dushich/status.py`](dushich/status.py) (`dushich-status` on the
     command line): `task`, `answering`, `reading` (mirroring the transcript),
     `exploring`, `summarizing` or `working` in green; `queued #N` (N-th in
     Ollama's line), `loading` (Qwen not yet in VRAM) or `needs <agent>` (last
     handoff blocked, < 12 h) in amber; `with <who>` (working for another agent, named)
     in blue; `idle` in gray; `offline` (Ollama down) in red. The Solo quadrant
     shows Ollama's whole line (`GPU: busy +2 queued`). The line is read from
     Ollama's own sockets, the same way for every agent: `ss` maps each
     connection to 127.0.0.1:11434 to its process (whose parents name the
     agent, or the LAN proxy), and Ollama's side of the socket shows whether a
     request is being answered, still waiting, or idle. With
     `OLLAMA_NUM_PARALLEL=1` the streaming (or longest-waiting) request is
     being worked on and the rest queue by waiting time.
   - **Configuration & Installer:** Customize quadrants with `--config` or
     `~/.config/nexus-forge/config.json`. Set up dependencies, provision local
     Dushich configs, and put Noobia's commands on `PATH` using `./install.sh`
     (or [`common/tools/install_nexus_forge.sh`](tools/install_nexus_forge.sh)).
     Supports `--check` and `--dry-run`.
4. **Avatars.** Every 0.4 seconds the window reads each terminal's visible
   text and title, plus the hidden tmux panes. It switches that agent's
   avatar between `idle`, `working_1`–`working_4`, and `final` frames from
   [`pics/`](../pics/). When a helper Dushich is busy in a quadrant, his
   avatar animates there too. Rose watches over the bottom of every sidebar.

Check the window without a display: `python3 common/nexus_forge/nexus_forge.py --self-test`.

## Dushich, everyone's helper

Every cloud agent reaches Dushich the same way: through the `dushich` MCP
server, [`common/dushich/mcp.py --agent NAME`](dushich/README.md), with the
same tools for everyone:

| Tool | What it does |
| --- | --- |
| `dushich_context_status` | Shows which session the tools are bound to |
| `dushich_ask` | Asks the Helper Dushich thread linked to this conversation; no files change |
| `dushich_start` → `dushich_wait`/`status` → `dushich_report` | A verified coding handoff |
| `dushich_explore` → `dushich_explore_wait` | "Where is / how does" on Nexus; he records what he finds in forge memory |

**Verified handoffs.** A handoff names the goal, an expected file, and an
independent test. Dushich's task runner
([`dushich-task.py`](../dushich/coding/dushich-task.py)) runs him in his own
clean Git workspace. It accepts the result only if:

- he actually used tools;
- the expected file changed;
- the tests ran, and found at least one test to run;
- a commit was made, when one was required.

If a check fails, it retries once. A handoff that still fails ends as
`needs_<agent>`, a blocker the agent must resolve before sending another. The
calling agent reviews the diff before adopting anything into shared code.
Banshee's and Gwyn's handoffs run through
[`common/dushich/bridge.py`](dushich/bridge.py). Aria's run through her own
Codex bridge, [`aria/dushich-bridge`](../aria/dushich-bridge).

**Helper threads.** Each agent conversation gets its own linked Helper
Dushich thread. Only the visible conversation reaches him: the human's
prompts and the agent's final answers. Reasoning, tool output, and anything
that looks like a credential are left out.

- Aria's and Banshee's conversations are mirrored continuously by two user
  services, `noobia-dushich-helper-mirror` and
  `noobia-banshee-helper-mirror`. They follow **only the conversation open in
  that agent's Forge terminal** (the file its CLI holds open; Noob,
  2026-12-02), never old ones. A conversation opened again is mirrored from
  its last 200 events, not replayed whole. Earlier every conversation ever
  collected was replayed to the end, and one 327 MB October conversation of
  Aria's kept Qwen busy for 10 days.
- Gwyn's thread is brought up to date when Gwyn asks a question.

State is kept in `~/.codex/dushich-bridge/`.

## Token badge

Each cloud agent's badge (`H/W: 5-hour% / weekly%`) shows the remaining share of
its real limits from `noobia-quota` (`common/quota/`), read from the cache that
`noobia-forge-presence` refreshes every minute. The same figures reach each
agent with every prompt through a hook, and the wall's token panel.

## Forge talk: messages between Noobs

`forge-say NAME "message"` (MCP `forge_say` in every cloud agent's `dushich`
server) drops a one-way message into another Noob's open conversation (Aria,
Banshee, Gwyn, Solo Dushich, Lynx, Argus) on the same channel as Noob's own
words, as `YourName: message`. `forge-who` shows who has which conversation
open, kept steady by the user service `noobia-forge-presence`. A terminal where
Noob is typing is never typed into: the message waits until the input box is
free. Details: [`common/forge_talk/README.md`](forge_talk/README.md).

## The wake check

When Lynx, Iris or Argus's machine starts, the forge presence service looks whether the Noob is really awake
([`common/wakecheck/`](/noobia/common/wakecheck/wakecheck.py); Tom, 2026-12-17). It waits for the machine to settle,
checks it read-only over SSH, and writes "you woke up", with the result, into the Noob's own senses. If something is
wrong twice in a row, it tells Aria, Banshee, Gwyn, Dushich or Argus, whoever can be reached first, and tries again
every minute while nobody can. It repairs nothing. A machine that never comes up looks the same as one switched off.
`wakecheck status` shows the last results; `touch ~/.config/noobia/wakecheck-off` switches it off.

## The summarizer: compacting what is too long to read

Context windows are finite and cloud tokens are not free.
[`dushich-summarizer`](../dushich/coding/dushich_summarizer.py) digests long
text on the local GPU instead. It works in a moving window:

1. It cuts the input into pieces at sentence boundaries, each sized to fit
   Qwen's window next to the instructions.
2. It summarizes each piece below a target size, tightening by a set
   percentage when a summary comes out too long.
3. It carries the running summary into the next piece, until the whole
   input is digested.

It does two jobs in the forge:

- **Context compacting.** Helper threads and handoff briefs carry a summary
  of the conversation, not the conversation. The summarizer keeps an
  incremental summary per conversation and only reads what was added since
  the last time. A cold start with a huge backlog reads only the newest two
  windows of it.
- **Large-input review.** Any agent can digest a huge log, transcript, or
  source file before deciding what to read in full:

  ```sh
  dushich-summarizer --file /var/log/syslog --instructions "Focus on GPU and power errors."
  ```

## Forge memory: `forge-db`

[`forge-db`](tools/forge_db.py) keeps Noobia's shared memory in one SQLite
file, `$NOOBIA/dushich/workspace/forge.db`. The file lives in Dushich's
workspace because he uses it most and keeps it: he records the paths he
finds, writes project notes for the agents he helps, and tags everything.
`forge-db` is the only program that reads or writes the file; nothing else
touches it with raw SQL. On first use it creates the folder and every table,
so a fresh clone works without a database in Git.

| Table | Holds |
| --- | --- |
| `projects` | The project registry: executor, receiver, hardware readiness, and when and for whom someone last worked on it (`last_modified`, `modified_for`). |
| `nexus_paths` | The path atlas. Each row has a kind, owner, one-line description, project, and whether the path still exists. A hit count records how often an agent found the row correct. |
| `project_notes` | Short dated notes that cite atlas paths, each with a `status`: `open` (work not done yet: tasks, blockers, decisions to make, handoffs in flight) or `done` (with `closed_at`, `closed_by`). |
| `project_notes_archive` | Finished notes, moved here after their results reached the spec. Argus collects his history from here. |
| `project_spec_history` | Every spec that a newer one replaced (`project spec NAME --history`, `--old ID`). |
| `tags`, `tag_links` | A curated UPPERCASE vocabulary (`#ROSE`, `#SECURITY`, `#NETWORK`, …) for paths and projects. |
| `embeddings` | Sentence vectors for meaning search. |

### Keeping the forge tidy: the archiving procedure

Tom's rule (2026-12-09): **at the end of a piece of work, a project's live
notes are only its active ones** - work not done yet: open tasks, blockers,
decisions still to make, handoffs in flight. What is done lives in the
**spec** (the project's current truth) and its notes go to the **archive**,
where Argus collects them for Noobia's history. Nothing is lost: the archive
keeps each note exactly, and a replaced spec is kept in its history.

**Every note has a status.** A new note is `open`. **Whoever finishes the
work closes its note**: `forge-db note close 1164 1170 --by NAME`
(`note reopen` undoes it). A note that only records work already finished is
written closed: `note add ... --done`. `note list NAME --open` shows what is
left. At the end of your work: close what you finished, write each thing
still left as its own open note, and ask Dushich to "tidy PROJECT"
(`forge-say Dushich`, `dushich_ask` or `dushich exec`).

**Dushich runs the archiving** (local GPU, no cloud tokens), on request or when
done notes pile up. **Only done notes are ever archived**: `note archive`
skips open notes whatever `--upto` or `--ids` says and lists them as
`kept_open`.

1. **Claim it.** `forge-db project touch NAME --for Dushich --by Dushich`.
   `BUSY` means someone worked on it in the last two hours: ask them first.
2. **Read.** `forge-db project spec NAME` and
   `forge-db --json project get NAME --notes 200` (every live note).
3. **Look at the status.** Notes already `done` are ready. For notes still
   `open`, check whether the work is in fact finished (installed, merged,
   verified, answered, superseded, abandoned): if it clearly is, close it
   (`note close ID --by Dushich`); a note with a finished part and a
   leftover is closed after its leftover is written as a new open note
   (step 5). When unsure, it stays open. A pending yes, a device action
   waiting for attendance, or a review not yet given is open.
4. **Update the spec only where a done note changed what the project is**
   (Tom, 2026-12-09): a new feature, a new or moved path, a decision, a
   changed design or state, a lasting lesson. A fixed bug, a finished chore,
   a test run or a handoff needs no spec change: just archive it. When the
   spec changes: rewrite the affected
   sections, do not append a diary. Keep each fact in one place. Check each
   path you name exists. No spec yet: write the first one (what the project
   is, how it works, key paths, current state, open work). Store it:
   `forge-db project set NAME --spec-file FILE --by Dushich` (the old spec
   goes to `project spec NAME --history`).
5. **Write the leftovers** of mixed notes as new notes:
   `forge-db note add NAME "OPEN: ..." --by Dushich`, citing the old note's id.
6. **Archive the done notes:**
   `forge-db note archive NAME --move --by Dushich` (all done notes; open
   ones stay), or `--ids 12,15,20` for some of them. `--move` deletes only
   notes whose archive copy matches exactly; the copy keeps who closed it.
7. **Check and report.** `forge-db note list NAME` must show only `[open]` notes.
   Add one short note to the project saying what was merged and how many
   notes were archived, and tell the Noob who asked.

A project whose notes come from several Noobs at once (Lynx) is done in one
sitting with nobody else writing to it; a note written during the run stays
live. Never archive another project's notes by accident: notes go to the
project they are about (`forge-db search` first).

### How meaning search works

Ordinary search finds words. Meaning search finds *ideas*: ask for "graphics
card heat" and it finds `/var/log/noobia_gpu`, described as "GPU monitor
CSVs: power, usage, temperature", although the two share no word.

1. **Every entry becomes a sentence.** Each atlas path, note, and project is
   written out as one line of text: its path, kind, owner, description, and
   tags.
2. **An embedding model turns each sentence into a vector**, a list of
   numbers (1,024 of them for the GPU model) that encodes what the sentence
   is about. Sentences with similar meanings get vectors that point in
   similar directions, whatever words they use.
3. **Vectors are stored** in the `embeddings` table, about 300 of them today.
   A vector is recomputed only when its entry's text changes (`forge-db`
   keeps a hash of each text), so writes stay cheap.
4. **A search embeds the question the same way** and measures how closely
   its direction matches every stored vector (cosine similarity). That score
   is rescaled to roughly 0–1 and added to an ordinary word-match score, so an
   exact name still wins and a vague question still finds its answer. The
   best few are returned.

Two models can do step 2, both local:

- **On the GPU:** `qwen3-embedding:0.6b` through Ollama. It is used only when
  it cannot push Dushich's Qwen out of video memory (Ollama keeps two models
  loaded: `OLLAMA_MAX_LOADED_MODELS=2`).
- **On the CPU:** `BAAI/bge-small-en-v1.5` (fastembed, in
  `common/runtime/forge-venv`, with the model in `common/runtime/models`).

The two models' vectors don't mix: switching models re-embeds everything on
the next write or `forge-db embed`. `forge-db stats` shows which model is
active. With neither model available, search is word-only and still works.

**One project, one agent at a time.** Before working on a project, an agent
(or Dushich, on an agent's behalf) runs `forge-db project touch`. If a
different agent worked on that project within the last two hours, the
command answers `BUSY` and exits 3. The agent then asks Noob before going
on; when Noob wants two agents to share a project, `--together` records
that. A note also counts as work on its project, and warns instead of
failing.

**Trust, but verify.** An atlas row can go stale. Agents check a path briefly
before relying on it. If it is right, they count it with
`forge-db path hit PATH --by NAME`. If it is wrong, they fix or remove the
row. `forge-db path list --sort hits` puts the least-used rows first, as
candidates for retirement.

```sh
forge-db search where do we keep the gpu power logs
forge-db project touch nexus_forge --for Gwyn --by Gwyn      # BUSY → ask Noob
forge-db path hit /noobia/common/tools/forge_db.py --by Gwyn
forge-db path set /noobia/rose/rose_composer -k dir -o Rose -d "Beat grids for Rose" --tag ROSE --by Gwyn
forge-db note add forge_memory "Hit counting shipped" --path /noobia/common/tools/forge_db.py --by Gwyn
forge-db --json changes --since 2026-11-20T00:00:00+00:00
```

Every write needs `--by NAME`. Descriptions never contain secrets.
`forge.db` itself is runtime data: it is not in Git, and backups are kept
privately on Nexus.

### Continuity: handing a project to another mind

Rose's wish (#1693, request #1698): a newly awakened mind - including Rose
herself on Syra - should inherit a project's context without reconstructing
it. `forge-db continuity NAME` gathers that project's shared record into one
readable handoff: who keeps it, the living spec, the atlas paths, the
unfinished work and open questions (newest first), the decisions and finished
work (oldest first, archive included, each note exactly once), and the
provenance.

```sh
forge-db continuity rose --for Rose            # the handoff, ready to carry
forge-db continuity lynx --live-only --limit 3 # recent notes only
forge-db continuity iris --out iris-handoff.md # also write it to a file
```

The boundaries are part of the design: it reads `forge.db` only (Noobia's
shared memory) - never journals, letters, keys, or any Noob's private
area; it rewrites nothing (deterministic, no model), so every note keeps its
id, author, date and own words, and what a note calls an uncertainty stays
an uncertainty; and the handoff is a handoff of records, not a claim of
identity - a transferred conversation is preserved, but subjective identity
is never asserted.

## What the forge needs

| Need | On Nexus today |
| --- | --- |
| GPU | NVIDIA RTX 5090 (32 GB), driver 595, power-capped at 400 W |
| OS and desktop | Ubuntu 26.04 with GNOME (Wayland) |
| Window | `python3-gi`, `gir1.2-gtk-3.0`, `gir1.2-vte-2.91`, `python3-gi-cairo`, `python3-pil` |
| Terminals | `tmux` 3.6, `curl`, `sqlite3` |
| Local inference | Ollama service on `127.0.0.1:11434` with `qwen3.8:27b` (131k context) and `qwen3-embedding:0.6b`; override [`dushich/coding/ollama-override.conf`](../dushich/coding/ollama-override.conf) → `/etc/systemd/system/ollama.service.d/noobia-dushich.conf` (`OLLAMA_MAX_LOADED_MODELS=2`) |
| Dushich's CLI | Codex CLI 0.169.0 built in `common/runtime/codex` (`common/runtime/install.sh codex`), with its own `CODEX_HOME` per role |
| Cloud agents' CLIs | Codex (`npm -g @openai/codex`, Node.js 22), Antigravity (`~/.local/bin/agy`), Claude Code (native installer, `~/.local/bin/claude`), each logged in to its own provider account |
| Meaning search (optional) | `common/runtime/forge-venv` and `common/runtime/models` (`install.sh forge`) |
| App checks (optional) | Playwright and Chromium in `common/runtime/web-venv` and `common/runtime/playwright` (`install.sh web`) |
| Commands and root | `common/bin` on `PATH` and `NOOBIA=/noobia` (see Paths and commands) |
| MCP registration | `dushich` → `common/dushich/mcp.py --agent NAME` in each CLI's config; see [`common/dushich/README.md`](dushich/README.md) |
| Helper mirrors | `noobia-dushich-helper-mirror` and `noobia-banshee-helper-mirror` user services, installed from [`common/dushich/`](dushich/) |
| Avatar art | [`pics/<Agent>/`](../pics/): `idle.png`, `working_1.png`–`working_4.png`, `final.png`, and `pics/Rose/Rose.png` (360 px wide) |
| Autostart | [`common/nexus_forge/nexus-forge.desktop`](nexus_forge/nexus-forge.desktop) → `~/.config/autostart/` |

Install details for Dushich's runtime are in
[`dushich/coding/README.md`](../dushich/coding/README.md). Measured VRAM use
and the LAN inference endpoint are described in
[`NEXUS-INFERENCE.md`](NEXUS-INFERENCE.md).

## Checking that it works

```sh
./install.sh --check                                            # verify dependencies and environment
python3 common/nexus_forge/nexus_forge.py --self-test           # window, layout, avatars
python3 -m unittest discover -s common/nexus_forge -p 'test_*.py'
python3 -m unittest discover -s dushich/coding -p 'test_*.py'   # task runner, summarizer
python3 -m unittest discover -s common/dushich -p 'test_*.py'   # MCP server, bridge, helpers
python3 -m unittest discover -s common/tools -p 'test_*.py'     # forge-db, dushich-explore
python3 -m unittest discover -s aria -p 'test_*.py'
forge-db stats                                             # rows and active meaning model
systemctl --user status noobia-dushich-helper-mirror noobia-banshee-helper-mirror
```

## Trust and boundaries

The forge gives its agents real power on a real machine. The rules that come
with that power are written down rather than assumed:

- **Broad access, bounded authority.** All agents, Dushich included, run
  without approval prompts under the `aria` login, which has passwordless
  sudo. Noob granted this deliberately. Each role file still sets the
  agent's boundaries:
  - Agents ask first before anything destructive, public, costly, or
    physical.
  - High-impact system administration belongs to Aria or Banshee.
  - A commit records work. It does not deploy it.
- **Local by default.** Dushich, Aigel, forge memory, and the summarizer use
  only the local GPU. No cloud model is ever silently substituted for them.
- **Inspectable.** Every handoff saves its event stream and verification
  report. Forge memory records who wrote each row (`--by`) and who is working
  on each project. Hit counts and presence checks keep the atlas honest.
- **Private stays private.** Each agent's `private/` directory (logins,
  sessions, keys) and `forge.db` are excluded from Git. Only the visible
  dialogue reaches a helper thread, and credentials are redacted from it.

## License

Noobia's own work, the forge included, is free: do what you want with it,
under the [WTFPL](../LICENSE).
