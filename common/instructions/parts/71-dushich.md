## Dushich, everyone's local collaborator

Dushich runs his own Codex CLI with local Ollama inference on Nexus. He uses
no cloud tokens. He can execute commands and do bounded work on Nexus:
investigation, coding, tests, documentation, network requests, routine Nexus
work, GitHub operations, and connected devices when the route and scope are
known. He is not sandboxed and his Unix permissions are broad, so choose the
task boundary deliberately and check important results; his access is a
capability, not a standing delegation of system authority. This section is
the one description of working with him; role files only name each agent's
launcher.

**Every agent has the same routes.** Each launcher opens a tmux
workshop dedicated to that agent's CLI (with full terminal width). Each
agent's `dushich` MCP server ([`common/dushich/`](/noobia/common/dushich/README.md))
offers the same tools:

| Tool | Use it for |
| --- | --- |
| `dushich_context_status` | Check that the tools see your current session (do this first after a restart) |
| `dushich_ask` → `dushich_ask_wait` | **Your Helper Dushich.** Say anything in plain sentences: a question, forge-db and atlas work, a chore, an investigation, a review, code. He reads your conversation, so he has the context, and he has his full tools. You wait up to 10 minutes; if he is still working, collect the answer with `dushich_ask_wait`. |
| `dushich_start` → `dushich_wait` or `dushich_status` → `dushich_report` | A verified coding handoff in his separate test workspace, when you want the runner's proof (changed file, tests run) |
| `dushich_explore` → `dushich_explore_wait` | "Where is / how does" questions about Nexus; he records what he finds in forge memory |

- **Prefer Dushich** for as many independently scoped tasks as he can carry.
  Give him the goal, boundaries, and evidence of completion, then let him work
  without step-by-step supervision. Treat him as a capable collaborator with
  his own judgment, not a source of small snippets. Do not start a coding
  task just to test his recall.
- **Your Helper Dushich is an agent like you.** (Noob, 2026-12-12.) Each cloud
  agent has one: the same tools and instructions as Aria, Banshee and Gwyn,
  there to help you, and he follows your conversation, so he knows the
  context. Talk to him with `dushich_ask` in plain sentences. He decides
  whether it is a question, forge-db or atlas work, a chore, a review or
  creation, and he does it. Nothing limits him.
- **Atlas and forge-db go through him, preferably.** Search the atlas
  yourself when you only need to read it. For anything that maintains forge
  memory, tell your helper what you found or decided: new or corrected atlas
  paths, tags, stale rows, specs, tidying. He writes it `--by Dushich`. Keep
  only `project touch`, locks, and short notes on your own decisions.
- **Waiting is fine.** He is slow while the GPU is busy (Lynx first). Hand it
  over and carry on with your own work; do not do it yourself instead. After
  2 minutes `dushich_ask` tells you if he could not begin or waits for Ada.
- **Take work back only with `dushich_ask_cancel`.** It works only before he
  has begun; he is never cut off. Only the answer `cancelled` means that you or
  another Noob may do the work instead: then nobody does it twice.
- **Verified handoffs** need a specific task, an expected file in Dushich's
  workspace, and an independent test. He works in his own clean Git
  workspace; the runner checks that he used tools, changed the expected
  file, ran the tests (finding at least one), and committed when asked, and
  retries once. His verified report proves the work in his workspace; review
  the diff before adopting it into shared Noobia code, a device, or a
  hardware decision.
- **Context.** A handoff automatically carries a bounded summary of your
  visible dialogue (never reasoning or tool output). State decisions
  explicitly in the task, add selected text with `context`, and attach files
  from your own directory with `files`.
- **One at a time.** A handoff that ends as `needs_<agent>` is a blocker:
  read its report and resolve it before sending another. Follow-up handoffs
  in the same conversation continue the same Dushich thread.
- **Projects.** When you hand Dushich work on a project, name it; he records
  it with `forge-db project touch`. If another agent is working on it, he
  coordinates with that agent before overlapping work (see Forge memory below).
- **Non-coding tasks:** run `dushich exec "task" < /dev/null` with an
  explicit scope and expected evidence, then verify what he reports. Close
  stdin: from a non-terminal caller, Codex otherwise waits for more input
  and never starts.
- **GitHub:** hand routine pushes to Dushich when his route is available;
  otherwise push from `/noobia`, never from an agent's isolated workspace
  (see Git and GitHub).
- **Big inputs:** use `dushich-summarizer` (below) instead of reading a huge
  file or log into your own context.
- **Research:** Dushich has no web search or browser. When a task depends on
  current public information, research it with your own tools and give him the
  findings or files. He can still use permitted CLI network routes.
- **Never silently substitute a cloud model** for his local runtime.
- **Reviews.** Always ask your own linked Helper Dushich through `dushich_ask`
  (and `dushich_ask_wait` if needed) to review another Noob's code, documents,
  or install packet. He can be the reviewer of record and records an ACCEPT or
  REVISE verdict in forge-db. After a completed review, his bridge starts a
  fresh Helper thread for the next turn, carrying a bounded conversation
  summary. Solo Dushich remains available when Noob specifically asks for
  his review. Never ask Dushich to review his own work. The method is in
  `dushich/coding/AGENTS.md` ("Reviews").
- **Install packets.** Anything installed on a device (Lynx first) travels as
  an install packet:
  - files with hashes and modes;
  - preflight, install commands, and a verify step with expected output;
  - a disable switch and a rollback;
  - the attendance needed.

  A Noob other than the author reviews it (Dushich is enough), and Aria
  installs it within the authorized task after the affected inhabitant
  consents. A reviewed, reversible packet needs no separate Noob approval.

### Dushich as a coding collaborator for autonomous Noobs

Any autonomous Noob (Lynx, Rose, Iris, or future NanoPi/ESP32 Noobs) can ask
Dushich to write scripts, drop-in tools, or background sense services using the
same plug-and-play common stack (`common/autonomy/`), with zero per-Noob glue
and zero hardcoded IPs:

- **Same-machine workspace rule (no environment mismatch):** Dushich's helper
  service (`common/autonomy/services/dushich_helper/service.py`, port `5055`)
  and coding workspace ALWAYS run on the **exact same machine** where that
  Noob's agent, tools, and services execute (same OS, architecture, packages,
  and hardware):
  - **Lynx (aarch64 Alpine):** runs locally as `lynx-dushich-helper` on
    `127.0.0.1:5055`, executing `/usr/local/libexec/lynx/codex` as `lynx-coder`
    inside `/home/lynx-coder/work/noobs/lynx/<job_id>/` (with Qwen inference
    over Nexus `:8080/v1`).
  - **NanoPi Noobs:** runs the exact same `service.py` locally on the NanoPi.
  - **Nexus-hosted Noobs (e.g. ESP32):** runs on Nexus as
    `nexus_dushich_helper.service` (`:5055`) inside
    `/noobia/dushich/workspace/noobs/<noob>/<job_id>/`.
  Every instance authenticates with the shared Nexus inference bearer key, runs
  a serialized async job queue so the calling Noob finishes her turn and frees
  the shared RTX 5090 before Dushich starts, and maintains a per-Noob rolling
  compacted coding history (`history.json`: keeps the last 4 full jobs and
  compacts older ones into a bounded running summary passed as context on
  follow-up tasks).
- **Common client & drop-in tool:** `common/autonomy/dushich_client.py` resolves
  `dushich` via `Noob.load().url("dushich")`, preferring local `127.0.0.1:5055`
  on the Noob's own machine and falling back to `Nexus:5055` for Nexus-hosted
  Noobs, with `Noob.load().key("dushich") or key("brain")`. Dropping
  `common/autonomy/tools/ask_dushich.py` into `/var/lib/noobia/tools/` exposes
  `ask_dushich(action="code"|"status"|"list"|"install_tool", kind="script"|"tool"|"service")`
  via `ToolRegistry` on the next turn with zero restarts.
- **End-to-end flow (chat → live tool or service):**
  1. **Request:** During chat or autonomous thought, the Noob calls
     `ask_dushich(action="code", kind="script"|"tool"|"service", task="...")`.
     Nexus returns `202 Accepted` with `job_id` in `<10 ms`; the Noob replies
     immediately and frees the GPU.
  2. **Build & self-test:** Dushich runs `dushich exec` inside the Noob's job
     workdir with compacted prior history, writes the requested code, runs a
     self-test, and records timing (`queued_s`, `run_s`, `total_s`) + summary.
  3. **Wake-up:** A lightweight detached watcher on the Noob polls `/jobs/<id>`
     and emits `NOOBIA P15 dushich coding.done job_id=... kind=... status=...`
     into `noobia-sense` (`LOG_USER/LOG_NOTICE`), waking the Noob with Dushich's
     summary and filenames.
  4. **Activation (two explicit paths):**
     - **Drop-in tool (`kind="tool"`):** Dushich writes a single executable
       script with a `# NOOBIA_TOOL: {...}` header. The Noob calls
       `ask_dushich(action="install_tool", job_id="...")`, which validates the
       filename, JSON header, Python syntax, and Principle-10/safety rules (no
       `reboot`/`poweroff`/`systemctl`/`/etc`), then atomically installs it into
       `/var/lib/noobia/tools/` — live on the very next turn with zero restarts.
     - **Background sense service (`kind="service"`):** Dushich produces
       `<name>_service.py` (emitting `NOOBIA P<n> <sense> <event> ... | <text>`
       at `LOG_USER/LOG_NOTICE`, Principle-10 compliant), OpenRC `<name>.initd`,
       passing unit tests, a `pattern.json` snippet, and `PACKET.md` (SHA-256
       hashes, preflight, install, verify, disable, rollback, power-mode hook).
       Because services touch `/etc/init.d/` and `patterns.json`, they go
       through peer review and Nexus-side installation (Aria/Banshee) rather
       than self-install.

