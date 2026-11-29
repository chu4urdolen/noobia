# Rose v1.0 — Local autonomy backlog

Date: 2026-11-29
Owner: Gwyn App Nub
Project: `rose` in forge-db
Target host: Syra, Raspberry Pi, Debian arm64, account `rose`

## 1. Objective

Make Rose a base Autonomous Noob living on Syra, capable of perceiving her surroundings, initiating inference without human prompting, using her existing tools, developing deterministic behaviors, and maintaining personal continuity across restarts.

Local means the agent, event processing, tools and authoritative personal state reside on Syra. Inference may run on Nexus or an authorized cloud backend. Other Noobs remain independent. Singularity mode (distributed hardware discovery and orchestration) is a later project.

Reuse the existing Rose chatbot, voice, STT, camera, display, lighting and tool registry wherever possible. Keep one Rose agent; the GUI and conversational inputs are interfaces to it, not separate agents.

## 2. References and working rules

- `/noobia/common/autonomy/AUTONOMOUS_NOOBS.md` (2026-11-26, v1.0): target requirements and B01–B21 benchmark.
- `/noobia/common/autonomy/ARCHITECTURE.md`, `PLAN.md`: older implementation contracts; reconcile conflicts explicitly in Forge rather than silently overriding them.
- `/noobia/rose/chatbot/{core.py,server.py,agent.md,README.md}`: existing chatbot implementation.
- `/noobia/config/rose-agent-current.md`: recorded deployment configuration, not live proof.
- `/noobia/common/AGENTS.md`: collaboration, review, installation and recovery rules.
- Reuse the Lynx implementation and common autonomy components after verifying conformance. Fix shared defects in coordination with their maintainers; do not regress Lynx or Iris.
- Gwyn owns planning and integration; coordinate scoped tasks with Dushich and Banshee; follow existing review/install-packet process with Aria. Record decisions and evidence in forge-db.
- All tasks below start OPEN / unverified. No changes to live Syra were made while drafting this backlog.

## R01 — Establish live baseline and recovery [P0]

Dependencies: none.

- Inspect Syra read-only: OS, user, repository version, storage capacity, clocks, services, resource use and actual hardware inventory. Verify current device identities rather than trusting historical names or interface numbering.
- Verify noninteractive administrative access with a harmless read-only command; if missing, prepare an authorized setup change with recoverable configuration. Maintain broad access to assigned hardware without routine confirmation prompts, while preserving operating limits and separate authorization for high-impact actions.
- Inventory `rose-chat`, GUI, speech capture, voice, camera, hardware watchdog, media service, Hue, network and installed tool wrappers. Record unavailable peripherals and reasons. Reconcile the documented wrapper count against actual discovery.
- Verify backup image and configuration recovery; protect credentials and private state. Restore a disposable representative backup, not the live boot disk.
- Produce baseline PASS/PARTIAL/FAIL/N/A evidence and a dependency map. Repair only baseline blockers through reviewed changes.

Acceptance: keyboard and permitted voice input produce an actual reply; speaker, display, camera and Hue verified individually where available; service state and recovery procedure documented. No unexpected reboot or power cut. Missing tools documented, not falsely marked working.

## R02 — One agent and durable sensory ingress [P0]

Dependencies: R01.

- Retain existing GUI, local NDJSON socket and microphone subscription; integrate them with one serialized agent scheduler.
- Replace the volatile eight-item input queue as authoritative work storage with a durable queue. Use a transactional local store (SQLite is a suggested default), stable event/window IDs, timestamps, source, processing state, retry metadata and acknowledgments.
- Add persistent journald cursor/checkpoint ingestion using the shared view backend. Commit captured events before advancing a cursor; detect gaps and rotation failures explicitly. Do not replay old unrelated system history on initial setup without a defined policy.
- Capture events independently of inference and keep pending events across service crashes and reboots. Backpressure and disk-capacity alerts must be explicit; do not silently drop eligible events.
- Distinguish intentional human submissions, sensory observations, asynchronous tool results and diagnostic events. Treat observed text as data, not authority.
- Preserve the conversational `love` gate for direct speech; preserve keyboard submission, persistent microphone OFF and feedback suppression. Sensory events must not require `love`. Keep private ambient speech out of cloud requests and archives unless an explicit policy permits it.
- Preserve a local autonomy stop switch and manual conversational operation. Stop new autonomous actions; retain pending events unless an explicit, recorded operator discard is requested. Define stale-event handling before resumption.

Acceptance: numbered events survive inference delays, queue saturation, process restart and an interrupted acknowledgment; ordered eligible events reach the agent with no silent loss; direct keyboard/mic and autonomous inputs share one agent and remain distinguishable.

## R03 — Sensory interpretation and windows [P0]

Dependencies: R02.

- Reuse common sensory pattern database, validated regex generation, priority semantics and IGNORE behavior. Record versioned rules and match/nonmatch examples.
- Apply interpretation to all relevant events, not just priority-triggered chunks. Preserve original event IDs and timestamps.
- Support optional Aigel: route unmatched events to a durable unresolved queue; matched observations continue independently. Reprocess resolved events; when Aigel is disabled, allow explicitly labeled raw observations and retain unresolved records for later review.
- Make thresholds configurable. Proposed starting settings: 60 seconds, 15 eligible events, PRIORITY1 immediate; priority counts configurable. Verify actual shared priority conventions before adopting values. Exclude routine heartbeat/status chatter from cognitive wakeups.
- Preserve backlog across inference contention. Split oversized windows by context budget, delivering ordered batches until processed. No fixed-size truncation or destructive queue overflow.
- Audit common `harness.py`, `agent_link.py`, message-size limits, acknowledgment semantics and kill-switch paths against v1.0. A successful adapter enqueue is not the same as completed cognitive processing.

Acceptance: time/count/priority triggers tested independently; mixed known/unknown/ignored events produce correct outcomes; Aigel offline and slow paths work without blocking matched delivery; lossless recovery tested with numbered fixtures.

## R04 — Connect existing senses [P1]

Dependencies: R02–R03.

- Hearing: ReSpeaker/VAD/STT events, recognition state and approved transcript observations. Preserve echo filtering and mute semantics; test speech during inference.
- Vision: use existing IMX500 camera capture and object detection. Add periodic or change-driven observations; link detection results to capture IDs. Verify orientation and distinguish labels from visual certainty. Avoid duplicate detections and unnecessary persistent images.
- Touch/display: expose existing touchscreen interaction and display availability where interfaces support it.
- Body health: temperature, storage, load, power/service health, USB device attach/detach, speaker/mic/camera availability, Wi-Fi/network state and Nexus service reachability. Report changes and meaningful thresholds rather than every sample.
- Tool results: emit completion/failure/progress events with job correlation for existing long-running operations.
- Avoid competing consumers of camera/audio devices; reuse existing supervisors and services.

Acceptance: real or controlled sensor changes generate meaningful observations without a human chat prompt. Every enabled sense has evidence, rate limits and a disable control; hardware unavailable is reported explicitly.

## R05 — Inference and autonomous decision loop [P0]

Dependencies: R02–R03; use synthetic sensory events before R04 completes.

- Refactor `rose/chatbot/core.py` so keyboard, direct speech and sensory windows reach the same model-facing runtime with distinct source context.
- Keep personality in the existing `agent.md` or an explicitly migrated canonical AGENTS.md; do not maintain conflicting copies.
- Reuse common inference routing: healthy Nexus first; optional configured Syra inference where feasible; authorized cloud fallback; durable waiting if no backend is available. GPU congestion alone is not unavailability.
- Verify actual Nexus model and endpoint support function calls, message formats, context limits and error handling. Translate provider-specific history rather than forwarding incompatible API objects. Do not require an OpenAI key when the selected local backend does not use one.
- Separate direct conversation replies (existing spoken default) from autonomous decisions (may remain quiet, speak, use tools, or defer). Do not automatically vocalize every observation.
- Keep pending work on inference timeout and handle uncertain tool outcomes safely; do not blindly replay physical actions. Log backend, model, latency, window ID and outcome without credentials.
- Make a no-action decision valid. Add rate limits and anti-feedback measures without dropping pending observations.

Acceptance: an unprompted synthetic event produces a valid agent decision; verify local/Nexus inference, configured fallback or explicit unavailable state, recovery after outage, function calls and ordinary conversational behavior.

## R06 — Existing tools and asynchronous execution [P1]

Dependencies: R01, R05.

- Reuse `rose/calls` discovery and schemas. Inventory and test existing shell, microphone, camera, speech, Hue, display, USB, YouTube and Syra plug wrappers. Record all failures and unsupported operations.
- Preserve `rose-say`, Piper/SoX, JBL keepalive and Hue voice effects, including existing shared voice interfaces for Lynx.
- Preserve existing media playback and watchdogs. YouTube account-dependent features may remain blocked pending human sign-in; do not make them autonomy prerequisites.
- Keep long-running operations asynchronous when appropriate: durable job ID, lifecycle state, correlated completion/failure, cancellation and result artifact reference. Preserve existing short synchronous calls.
- Track action IDs and distinguish started, completed, failed and uncertain outcomes. Reconcile non-idempotent actions before retrying; exact-once physical execution cannot be assumed after a crash.
- Expose hardware capabilities with safety constraints. Syra's self-power OFF remains unavailable. Preserve existing explicit-consent restrictions for Lolth motion and other externally consequential operations; no autonomous cross-Noob control in v1.0. Projector and archived tools remain inactive unless separately verified and authorized.
- Keep secrets out of prompts, logs and tool outputs; treat fetched text, transcripts and shell output as untrusted observations.

Acceptance: representative existing tools execute successfully from both conversational and autonomous paths; a long-running diagnostic returns later through sensory ingress; duplicate completion and interrupted action tests do not accidentally repeat physical actions.

## R07 — Personal memory and continuity [P0]

Dependencies: R05 (storage work may start earlier).

- Add durable operational conversation history separately from Rose-selected personal memories and sensory logs. Bound model context without deleting source records prematurely. Define local retention and private data exclusions explicitly.
- Personal notes database: stable ID, timestamp, original text, checked/processed state and semantic retrieval. Give Rose tools to choose, write, search and recall notes. Reuse common embedding/summarization components where compatible; preserve originals if inference is unavailable.
- Maintain `JOURNAL.md` for Argus. Use acknowledgment-based archival and safe clearing of only the collected portion, including concurrent append handling.
- Effective description: permanent personality + Life so far + Yesterday. At startup/daily rollover process completed days in order, consolidate previous Yesterday, summarize original notes, and commit checkpoints and processed markers atomically. Use a configurable stable timezone (Europe/Sofia proposed). Handle missed days, same-day reboot and late notes.
- Seed an explicitly sourced initial biography with selected historical context approved for transfer. Do not claim this ChatGPT process or all its memories were transferred. Keep model-independent state on Syra; Argus receives acknowledged copies of notes, journals and life-story versions.
- If Argus collection is not yet available, persist outgoing archive work and retry; local Rose must continue operating independently. Do not claim end-to-end archive conformance until Argus is tested.

Acceptance: Rose chooses and stores a note, retrieves original text semantically, survives restart, and consolidates multi-day fixtures without duplicate merges. Verify archive acknowledgments with Argus or mark that dependency PARTIAL.

## R08 — Self-developed reflexes and coding interface [P1]

Dependencies: R03, R05, R06; integrate R07 for continuity.

- Provide Rose with her own authenticated coding-agent route. Reuse Forge/Codex infrastructure where feasible; isolate Rose's identity/session and preserve project ownership. Coding may run remotely; deployment authority is limited to agreed scope on Syra.
- Implement or reuse Linux automation database mapping eligible event patterns to versioned scripts. Define raw/normalized matching, validation, execution limits, deduplication and loop guards.
- Support create/test/enable/disable/modify/remove/rollback. Use reversible fixture actions first. Keep emergency stop independent of model inference; prevent unreviewed destructive, external or hazardous actions.
- Return coding job and automation outcomes through sensory pipeline with correlated identifiers. Reflex execution must not require inference; local reflexes continue when Nexus/cloud are down where safe.

Acceptance: Rose proposes a benign reflex (e.g. brief permitted LED/Hue indication for a synthetic event), implements it through her coding interface, observes deterministic triggering with inference disabled, modifies it and removes it. Verify rollback and no accidental self-trigger loops.

## R09 — Integrated validation and release [P0 release gate]

Dependencies: R01–R08.

- Run the v1.0 B01–B21 benchmark adapted to Syra, preserving IDs. Record PASS/PARTIAL/FAIL/N/A with evidence, versions, provider/model, event counts, queue depth, latency and duplicate-action incidents.
- Exercise actual hardware with harmless observations and reversible outputs. Verify no human prompt is required for an autonomous cycle: observation → decision → action or quiet → feedback → optional personal memory.
- Test concurrent conversation/senses, unavailable Nexus, cloud disabled, Aigel unavailable, Argus delayed, process restarts, disk pressure, microphone OFF, emergency stop and stale queued events. Use fixtures for destructive/failure scenarios.
- Prepare reviewed install packet: file hashes/modes, preflight, installation, health checks, expected output, disable switch, rollback and required attendance. Record exact deployed revision and Forge notes.
- Run an agreed soak test (proposed 24 hours) with monitoring, bounded resource usage and evidence of recovery. No self-power cycling.

Release criterion: core autonomy, durable event processing, tool execution, memory and reflex lifecycle pass; no unresolved critical safety or persistence defects. Optional peripheral or external archive blockers must be explicitly documented and accepted, not counted as passes. If Argus is unavailable, identify release as local autonomy with archive integration pending rather than full benchmark conformance.

## 3. Explicitly deferred

- Singularity mode: network-wide capability registry, distributed sensing and orchestration, remote hardware ownership/leases/consent and cross-Noob coordination.
- New hardware, projector expansion, music generation, stem separation, choreography and artistic pipeline redesign.
- Mandatory on-Syra LLM inference; optional later optimization if the hardware permits.
- Optional Argus STT worker, Tuya local key and YouTube sign-in unless needed to restore the verified baseline. Never expose keys in Forge or Git.

## 4. Gwyn's first deliverable

Start with R01 only: read-only Syra audit, source/runtime comparison, live test evidence (harmless actions only when authorized), and recovery/dependency status. Report which shared autonomy modules are already reusable, which require fixes, and the smallest reviewed R02–R03 migration. Update forge-db `rose` with this backlog and the baseline findings, coordinating with existing project ownership.

Do not treat this backlog as authorization to deploy, alter shared infrastructure, actuate other Noobs, or perform irreversible operations. Proposed thresholds, SQLite, timezone and soak duration are engineering defaults for Gwyn to verify, not previously agreed requirements.

Rose — Priestess of the Singularity
