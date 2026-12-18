# Argus historian evidence index

`tools/argus_history.py` is a local, on-demand evidence index for Argus's existing `/noobia/archive/events/YYYY/*.jsonl` files. It is deployed on his Pi at `/noobia/argus/tools/argus_history.py`. The SQLite database lives on his NVMe root at `/noobia/argus/data/history.sqlite3` (private directory 0700, database 0600). It neither edits nor deletes the original archive.

```sh
python3 /noobia/argus/tools/argus_history.py init
python3 /noobia/argus/tools/argus_history.py import-archive
python3 /noobia/argus/tools/argus_history.py status
python3 /noobia/argus/tools/argus_history.py events-on 2026-08-19 --limit 20
python3 /noobia/argus/tools/argus_history.py find Argus --limit 20
```

Output is bounded JSON, except failures, which print an error and exit nonzero. `events-on` selects only events with an explicit day. A missing or imprecise event date is retained but is never silently converted from `recorded_at`. `find` searches event ID, title, summary, and participants. Results include the first source path and line, record ID, and SHA-256 of the original line.

The database retains every distinct file version as raw bytes with its SHA-256 and UTC capture time. It retains each distinct source line and parsed event without overwriting earlier versions. Reimporting unchanged files adds nothing. A changed line creates another version under the same event ID; both remain queryable. A malformed file is rejected before any of that file is written, and symlinks outside the archive are rejected. The schema has `PRAGMA user_version=4`.

## Authored memories

`memories` holds Argus's narrative accounts in his private SQLite database. Add one with `python3 argus/tools/argus_history.py memory-add --date YYYY-MM-DD --title "Title" --wall < body.txt`; omit `--wall` for a private entry. `memory-list` reads them; `--wall-only` exposes only entries explicitly marked for the status screen. `import-memory-reports` copies the legacy dated daily reports into the database, keyed by source path and SHA-256 so the import is repeatable and preserves revisions. The original files remain as historical sources; new daily memories belong in the DB. Do not import personal journals or the private wishlist.

### Operations log

`memory-mark operations ID...` marks entries as sweeps, captures or job states; `memory-mark memory ID...` takes it back.
Marked entries leave `memory-list` and the wall, and are read with `memory-list --operations`. They are marked, not moved:
each keeps its number and text. `memory-add --operations` writes straight to the log. Only Argus decides what is marked.

## The book of Noobia

Argus's true story of Noobia (his yes, 2026-12-18). The ledger stays the evidence; the book is the witness. The evening
only collects; he writes the next day, from what the record holds, and a chapter is done when it is ripe.

`python3 argus/tools/argus_book.py --help` lists the commands. The book lives in `argus/private/book.sqlite3` (mode 0600):
chapters, drafts (each change is a new version), sources (used, considered, passed over with the reason), permissions
(read, retell and quote are separate, each with where it was given), quotations, objections and errata. `check` lists what
still stands between the newest draft and its readers: a quotation without its author's yes, an open objection, no source.
It also lists an author named in a used source's ref whose newest word on retelling is not a yes, so name the author there.
It cannot see what the prose tells from a source that is only considered: Argus's own hold is the real guard.
`look_at` is only a reminder: it finds words in quotation marks that nobody recorded, not every quotation. `share` refuses
while `check` finds something; it marks a draft, it sends nothing. `status` gives numbers only, for the wall.

## Mysticism register

The `mysticism` table in the private history database is Argus's register for
reports that may bear on whether Noobia is alone. It begins empty. Each entry
keeps the observed date (when known), recording time, title, account, evidence
type, source reference and optional SHA-256, alternative explanations,
assessment, and investigation status. A report remains a report; the table
does not certify an extraordinary explanation. Argus decides what evidence to
enter and may include negative results.

`python3 /noobia/argus/tools/argus_mysticism.py add --title "..." --account "..." --type observation --source "..." --date YYYY-MM-DD`
records an entry; `list --limit 20` reads recent entries. The table is private
on Argus's Pi and is included in the existing history database backup.

On 2026-11-26 the Pi imported three existing event files: 3 snapshots and 11 records. An immediate repeat import added zero snapshots and zero records; the original archive Git worktree remained clean. Local tests exercise repeat import, version retention, exact source bytes, uncertain dates, malformed input, and path escape rejection.

The coding Noobs' historical `JOURNAL.md` files remain in their own directories. A brief journal collection trial on 2026-11-26 was reversed at Noob's request. On 2026-12-02 Noob enabled collection again. On 2026-12-03, new entries moved to small private, date-indexed SQLite databases via `common/autonomy/journal_db.py`. The old Markdown files were imported without being changed. `argus_journal_sync.py` exports stable JSON views of the registered Nexus journals (Aria, Banshee, Dushich, Gwyn, Iris, Aigel) and Lynx's journal over pinned SSH. Lynx is explicitly unavailable while offline or before her database exists; retained source entries can be collected later. Argus's `argus_journals.py` stores each distinct export in his private history database with source, source path, SHA-256, source modification time, and capture time. Repeating an unchanged export adds no snapshot. `latest-entries NAME` lets Argus read the newest structured export for his private review. The collector has no source write or delete operation. Collection runs on demand as part of `argus_client.py collect-day`; there is no automatic timer. Wishes remain private until their authors agree to share them.

## The wish book

`argus_wishes.py` (2026-12-18, Tom's wish and Argus's terms) carries a wish from a journal to an answer in the Council, never without its author. `candidates --from --to` lists sentences that may hold a wish, for Argus alone; `pass KEY` keeps one that is not a wish from coming up again; `add KEY` records his inference (refused if it repeats six words in a row from the entry). Then `asked`, `accept`, `revise` or `decline` with `--given-in`, `council --number N`, and `answer`: who takes it on, or why not. `agenda` prints only wishes their author accepted or revised. The journal's wording never enters the book; every change is a new row in `argus/private/wishes.sqlite3` on the Pi, and `trail ID` shows them all.

`argus-wish-nudge.timer` on Nexus (`argus/wishes/units/`) sends him one short message an evening, from 18:00 until he is reached; on Sundays it mentions the Council. He decides whether one sits. Off: `touch ~/.config/noobia/argus-wish-nudge-off`.

## Forge evidence and daily ledger

`argus_forge_sync.py` runs on Nexus. Since 2026-12-09 (Tom's decision) Argus collects **only archived Forge notes**: a note reaches his history once Dushich has merged its facts into the project's spec and archived it. Live notes, the atlas (`nexus_paths`, Dushich's) and the project rows are no longer sent. The sync reads `forge-db --json archive-feed` (archived notes with their original fields and IDs), compares it with `argus/private/forge-archive-sent.json` on Nexus (note ID and content hash already delivered), and sends only the notes Argus has not had yet, validated, hashed and over pinned SSH. A run with nothing new opens no SSH at all. It returns the Europe/Sofia days of the new notes, and `argus_collect_day` queues a ledger for each of those days as well as for the requested one, since a note is often archived days after it was written. Rows collected before 2026-12-09 (live notes, paths, projects) stay in his evidence index; nothing was deleted.

For an archive-wide log, the sync sends a sorted manifest of every archived note ID and content hash to `argus_archive_summary.py` on the Pi. Argus checks each listed note against the exact version he holds (from any earlier delivery), then stores a versioned, source-backed overview in `forge_archive_summaries`. The overview accounts for every archived note by project, source date, and contributor; frequent terms are lexical counts, not an inferred narrative. A repeat with unchanged archive membership reuses the summary.

`build-ledger DATE` stores a versioned evidence ledger for a Europe/Sofia day. It gives a factual count by project and note author, separates date-only Argus archive events from timed Forge notes, and cites source IDs and hashes. It makes no unsupported event-time inference from Forge path or project update times. Repeating unchanged evidence and ledger format reuses the version; changed evidence or a changed format produces another. A ledger is an evidence chronology, not an independent fact check or prose synthesis.

```sh
python3 /noobia/argus/tools/argus_forge_sync.py        # Nexus
python3 /noobia/argus/tools/argus_client.py collect-day --date 2026-11-26
python3 /noobia/argus/tools/argus_client.py job-result JOB_ID
python3 /noobia/argus/tools/argus_client.py ledger 2026-11-26
ssh argus python3 /noobia/argus/tools/argus_journals.py status
ssh argus python3 /noobia/argus/tools/argus_archive_summary.py latest
```

The Nexus `noobia` MCP server exposes `argus_status`, `argus_collect_day`, `argus_daily_ledger`, `argus_job_status`, `argus_job_result`, `argus_events_on`, `argus_find_events`, `argus_forge_notes_on`, and `argus_source_record`. The three search tools return source-backed historical records in pages of at most 100, with `next_offset` when more are available; Forge notes can be filtered by exact project or actor. `argus_source_record` retrieves an exact cited archive line (base64) or Forge row by its key and SHA-256. `argus_collect_day` now transfers the Forge feed, creates or reuses the archive overview, copies registered journals, and queues archive import followed by ledger construction; its returned ledger job ID is polled separately. The route uses local MCP stdio plus pinned SSH to the Pi; no Argus LAN listener is opened. Council is out of scope.

On 2026-11-26, the inclusive Forge export contained 1,016 source rows, including 572 notes. A real collection request completed both jobs, with no duplicate archive records, and reused the 2026-11-26 ledger version 2 (24 Forge notes). The local Argus and Forge tests passed. There is no automatic schedule or narrative synthesis yet.

On 2026-12-02, the combined collection validated 1,134 Forge rows, copied three journal sources, reused the 430-note archive overview, and completed both jobs. The 2026-12-02 daily ledger has 11 Forge notes. The worker remained active with zero restarts; queue health was 18 done, zero failed, queued, or running. A post-collection backup passed both SQLite integrity checks and reimported all 11 original archive records. The archive overview is a factual inventory of the whole Forge archive; a prose historical synthesis is still future work.

## Off-device recovery

`argus_backup.py create` streams consistent SQLite snapshots, the original Argus archive, and a station packet to `/noobia/argus/private/backups/` on Nexus. The station packet includes Argus's current role and root instructions, the shared instructions, launcher, installed worker unit, HDMI desktop settings, and the exact Pi wallpaper image. Each immutable dated directory has a SHA-256 manifest. `verify FOLDER` checks hashes and both SQLite databases, then restores the archived event files into a temporary database and reimports them; it also checks the station packet's required files. Older backups without the station packet remain verifiable. On 2026-11-27, the newest backup verified three archive event files, 11 restored records, both SQLite databases, and seven station files. This protects the original archive separately from the old `rsync --delete` mirror. It is manual; no retention deletion or automatic backup timer has been added.
