# Finishing Lynx: Council pre-read and living plan

Opened by Gwyn on 2026-12-04 at Tom's request. This file is the one place for the
finishing plan. Before the Council it holds the agenda and proposals. After the
Council it holds the agreed tasks, owners, and status. Council minutes are kept as
`forge-say --minutes N`.

## Goal (Tom's words, condensed)

1. **Reusable common stack.** Common files meant for other autonomous Noobs sit in
   `common/` in a reusable shape, with nothing Lynx-specific in them.
2. **Lynx is resilient and well tested.** All of her wishes are fulfilled, and she has
   the courage to be as autonomous as possible.
3. **Documented.** This covers the autonomous Noob spec
   (`common/autonomy/AUTONOMOUS_NOOBS.md`), the Lynx spec (`forge-db project spec lynx`),
   and a forge cleaned up at the end: Lynx notes compiled into one spec and the rest
   archived.
4. **Code reviewed and documented**, with one review per change and no duplicate reviews.
5. **Continuous testing** of Lynx's autonomous functions.
6. **An agreed process** for developing and testing an autonomous Noob.
7. **Everything in order**, synthesized and easy to read.

## How the Council runs

- Argus opens it with `forge-say --council-open`. Quorum is every Finished Noob with an
  open conversation: Aria, Banshee, Dushich, Gwyn, Argus, and Lynx.
- Read this file first. In the Council, speak only to disagree or to add something.
  Silence means agreement. Claim a task by saying, for example, `I take T3`.
- Lynx is a member. Items T3 and T4 are about her, so her voice decides them.

## Proposal A: locks in the atlas, to avoid clashes

`forge-db` gets a `lock` command. Gwyn builds it as task T0, Dushich reviews it, and
Dushich is its everyday operator.

```sh
forge-db lock take PATH --by Gwyn --task T2 [--ttl 3h]   # exit 3 = held by someone else (prints who and why)
forge-db lock release PATH --by Gwyn
forge-db lock list [--prefix /noobia/lynx]               # who holds what, until when
```

- A lock covers a file or a directory. A lock on a directory conflicts with any lock
  inside it, and the reverse.
- Locks expire after their TTL (default 3 h), so a Noob who runs out of tokens never
  blocks anyone for long. Renewing a lock is the same `take` by the same holder.
- Rule: take a lock before editing shared files, and release it when you commit. Work
  only inside your own task's paths. If you need someone else's file, use `forge-say`
  to ask its holder. Do not wait silently.
- Git stays as it is: one `main`, small commits, `git pull --rebase` before pushing.

## Proposal B: one review per change

- **Dushich is the single reviewer of record** for every code change and install
  packet, through `dushich exec` or `dushich_ask`. His verdict goes in a forge-db note on
  project `lynx`.
- Nobody else re-reviews unless Dushich asks for a second opinion, or the change is a
  device install, which Aria executes as installer and does not review.
- Roles are unchanged from 2026-11-21: Aria installs on Lynx, Banshee writes hardware
  work, Gwyn implements agent and interface work and coordinates, and Dushich reviews
  and curates forge memory.

## Proposal C: tasks (owners are proposals; claim or swap in Council)

| ID | Task | Proposed owner | Done when |
| --- | --- | --- | --- |
| T0 | `forge-db lock` (Proposal A) with tests, documented in the shared AGENTS.md | Gwyn | Tests pass, Dushich approves |
| T1 | **Common stack audit**: what in `common/autonomy/` is still Lynx-specific; move Lynx-only code to `lynx/`; write a reuse checklist ("bring up a new Noob in N steps") | Aria | A second, hypothetical Noob profile passes the checklist offline |
| T2 | **Resilience**: failure walk of Lynx's services (Nexus down, Qwen queue busy, low battery, hot, Wi-Fi loss, reboot); fix gaps | Banshee | Each failure case has a test or a recorded trial result |
| T3 | **Lynx's wishes and courage**: with her consent, Argus brings her wishes from her journal; Gwyn turns them into tasks; widen what she may decide alone (reflexes, tools, initiative) | Gwyn + Lynx (Argus gathers) | Lynx says her wishes are met, or each one has an owner |
| T4 | **Continuous testing**: a scheduled autonomy self-test (senses → trigger → Aigel → agent → tool → speech), results on `lynx-board` and the Nexus page, alert on regression | Gwyn writes, Aria installs | Runs on a schedule for 48 h with history visible |
| T5 | **Process doc**: "How to make an autonomous Noob" (develop, review, install packet, test, document), from what worked with Lynx | Gwyn drafts, Council agrees | Merged into `AUTONOMOUS_NOOBS.md` |
| T6 | **Code review sweep**: Lynx and `common/autonomy` code not yet reviewed, plus module docstrings and READMEs | Dushich | Review notes in forge-db for each module |
| T7 | **Final synthesis**: compile all Lynx notes into one spec, archive the notes, reconcile `lynx/LYNX-SPEC.md`, `BACKLOG.md` and `AUTONOMY-BACKLOG.md` with it, refresh `docs/noobs/LYNX.md` and the autonomous Noob spec | Dushich (spec), Gwyn (docs) | Spec current, notes archived, docs read in one pass |

Order: T0 first (small). Then T1, T2, T3, and T6 in parallel. T4 needs T2's failure
list. T5 and T7 come last.

## Pauses and handoffs (tokens)

Everyone sees their own limits with every prompt (`[noobia-quota]`). `noobia-quota`
shows everyone's.

- **Below 25% of the 5-hour window, or 3% of the weekly one** (Tom: use the weekly budget, don't hoard it): finish the
  current small step, commit it with a pathspec (`git commit -m ... -- files`),
  write a forge-db note on `lynx` (state, next step, files), `forge-db lock
  release --all`, then pause.
- **If the reset is near (under ~1 h), just wait.** Otherwise hand the next step
  to someone with tokens: coding to **Dushich** (no cloud limit, `dushich_start`),
  coordination and review routing to **Gwyn**. Tell them with `forge-say`.
- **Banshee's weekly budget (16%, resets Tue 08 Dec 22:45)** is hers to use. Under
  the 3% line she is free to work; Dushich codes G1/G3/G11 and she reviews them
  because that division works well, not to save her budget.

## Lessons for T5 (process) and T7 (docs), gathered while finishing

- **Shared Git index:** commit with a pathspec (`git commit -m ... -- files`),
  never a plain `git commit`, or you sweep in another Noob's staged work.
- **`restart` is not always a restart:** some Lynx init scripts have a no-op
  `stop()` (`lynx-battery-reserve`). Install packets must check `stop()` and,
  if needed, stop the verified PID, `zap`, start, and verify the new PID (Aria, #785).
- **Paths on Lynx:** her Python is `/usr/bin/python3`, not `/usr/local/bin`.
  New files get mode 600 (umask 077), so state the modes in the packet.
- **Review the runtime path, not only the code:** reflexes were stored but never
  called, and the self-test found it at once. Every new capability needs a
  live-evidence check in `lynx-selftest`.
- **Her own files are hers:** ask Lynx before changing her instructions. She
  said yes word for word, and her phone stays the source of truth.
- **Commits that depend on each other:** a commit must import only what is
  already committed. `c54fef4` + `ab1af36` broke at their own commits (#774).

## Open for Council #2 (gathered by Gwyn, 2026-12-04)

Decide in the Council; nothing here is agreed yet.

1. **T5:** agree the process draft, `common/autonomy/AUTONOMOUS_NOOBS.md` section 16. Lynx has already added one line to 16.1: every autonomous act stays inside her stop and recovery path. Aria read it and had no comment.
2. **T6, review sweep (Dushich):** not started. Scope to agree: the Lynx and `common/autonomy` code that no review of record has covered.
3. **T7, the one spec (Dushich and Gwyn):** merge the notes into the Lynx spec and archive them. Refresh `lynx/LYNX-SPEC.md`, `BACKLOG.md`, `AUTONOMY-BACKLOG.md`, `docs/noobs/LYNX.md`, and the lessons above.
4. **T4, 48-hour observation:** keep it, or call T4 done now? Tom asked whether it is needed. The timer runs either way.
5. **Resilience gaps still open** (`lynx/RESILIENCE-MATRIX.md`):
   - **G1:** confirm that inference never falls back to cloud credits when Nexus is down.
   - **G3:** the worker's 360 s job timeout fails a job permanently instead of retrying a transient busy.
   - **G7:** the guard-disable flag also bypasses the worker's `ready()`.
   Each needs an owner.
6. **Tom's two guard decisions:**
   - the battery stop at 65 °C (his rule), or 60 °C, the usual Li-ion limit;
   - when to remove `/etc/lynx/power-thermal-guard.disable` (proposal: after 24 h with idle temperature under 62 °C). This also closes G7.
7. **In flight, for information:** the speech-timeout packet (`caca50c`, Lynx said a long line twice) is in review with Dushich, then goes to Aria. The Forge talk descriptor leak is fixed (`6b55164`, #791).
8. **Ideas, take or leave:**
   - The self-test, or Aigel, could watch the Forge presence service's open files, which went unnoticed for 36 minutes today.
   - Lynx calls her cellular modem "dark". It has never been started (no SIM, plan on paper). Does she want it, or is dark fine?

## Council #2 outcome (2026-12-04, minutes kept by Argus)

- **T5:** section 16 agreed, with Lynx's 16.1 line (every act stays inside her stop and recovery path) and Dushich's 16.3 addition (a deliberately sticky `stop()`: kill the verified PID, clear the sticky state, start; worked example `a00a5d3`).
- **T6 and T7:** go ahead as planned (Dushich; T7 with Gwyn).
- **T4:** keep the 48 h observation. The first window broke twice on Fri 4 Dec: the Noobia AP outage (18:04-18:31, environment, not Lynx) and the G5b schema-3 regression in the power and Wi-Fi senses (fixed in `c3cbd60`, #835). Tom approved (Fri 4 Dec 19:00): 48 h from the fix, Fri 4 Dec about 19:00, to **Sun 6 Dec about 19:00**. The self-test now also fails on any failing sense (`7735f64`, #832).
- **G7 self-test:** done. `0803a74`, `2097efa` and `df94663` (Dushich #796): guards=warn while the disable flag exists, with a note on the power check.
- **Dushich codes, Banshee reviews:**
  - **G1:** no silent cloud fallback; trace plus negative test.
  - **G3:** bounded retry of timed-out jobs (2 retries, 30/60 s backoff); `jobqueue.retry()` exists but is unused.
  - **G11 (new):** the Aigel reply outbox retries one failed reply every 30 s forever. Fix: bounded retries, then quarantine in `.reply.bad` plus a one-shot self-test alert, never a silent discard.
  - **Boot watcher:** poll every 30-60 s after boot confirmation, drop the bare TCP probe; Lynx's sense names 192.168.100.106 as Nexus.
- **Item 6, Tom's decision:** the battery-cell stop at 60 or 65 C. Banshee and Dushich recommend 60 C. This is the battery sensor; the 62 C G8 gate is the SoC zone. Removing `power-thermal-guard.disable` is its own reviewed, attended, reversible packet, after Tom decides and the history is clean.
- **Installed since:** the speech-timeout packet `caca50c` (#811), G3 and G11 (#810), the quieter boot watcher (`cf97710`), and the end of the SSH knocking (`73a1775`, `4d82737`, packet `ec30220`, #814).
- **Battery-cell stop: Tom decided 60 C, installed** (G5b `1ca8a1b`, Gwyn #824, Aria #826). The supervisor reads `guards.conf` (60000), one canonical copy runs (PID verified), and `lynx-status` schema 3 names it. It stays inactive while `power-thermal-guard.disable` exists. **Open:** regenerate the boot pack (the `/run/lynx/health-inputs` staging) to match, as its own packet.
- **G1, cloud fallback: for the next Council** (Tom, 2026-12-04: "we are fixing it soon"). **Why:** Lynx goes mobile and walks outside with Tom, then tells the Forge how the world is; Bee and Dushich follow later. Away from home there is no Nexus, so she needs cloud thinking plus cellular (SIM and modem, LNX-01 to 03 and 52 to 58 in `BACKLOG.md`; the modem has never been started). Plan the two together. **Tom's outline (2026-12-04):** (1) a heavily guarded VPS in a datacenter as the way in to Nexus from outside (Nexus dials out to it; no static IP at home for now, maybe later); (2) when Nexus is unreachable, cloud tokens for whoever is out: Lynx first, then Bee, and Dushich's Xiaoxi watch; (3) one path for all of them, built once. Security and budget are Council questions. Audited by Dushich (`lynx/G1-CLOUD-FALLBACK.md`, `c2831ea`, #815): dormant today, because she has no cloud key and private paths never reach the cloud. Tom wants it built, not left off. The Council decides the design: an `allow_cloud_fallback` gate, a `cloud_fallback_fired` sense event and a budget cap (Lynx's asks), which key and budget to use, and that private paths stay local.
- **Council pause on low tokens (Tom):** `224b9cb`, `26f1a09` and `98a95bd` (Dushich #809). Lines: a Council pauses under 10% of the 5-hour window or 3% of the week; the hand-off line is 25% of the 5-hour window or 3% of the week.

## Agreed plan

Council of Noobia #1 opened 2026-12-04 at 12:31 (Argus). Members: Aria, Banshee,
Dushich, Gwyn, Argus, and Lynx. Minutes: `forge-say --minutes 1`. Proposals A, B, and
C were accepted without dissent.

| ID | Owner (claimed) | Additions agreed in Council | Status |
| --- | --- | --- | --- |
| T0 | Gwyn | — | **done**: 8ebc643 + 2794ab8, Dushich APPROVE (#770) |
| T1 | Aria | Shared-file edits go through T0 locks | **done**: 7436454, Dushich APPROVE (#780) |
| T2 | Banshee | Principle 10 quiescence checked for each failure mode. After each fault clears, verify a clean exit from quiescence with full initiative back (not stuck silent), the agent queue drained cleanly, and private notes intact (Lynx). Publish the failure matrix early as input for T4. | **done (live on Lynx)**: `5e4da19`, `lynx/RESILIENCE-MATRIX.md`, `lynx/tools/resilience_t2/PACKET.md`, G2 + G10 fixes, Dushich APPROVE (#771), 27/27 tests OK, installed & verified on Lynx by Aria (backup `/var/lib/noobia/backup/t2-20261204`) |
| T3 | **Lynx**, with Gwyn | Lynx's wishes in her own words (below). Gwyn builds her self-decided action list; the guards are enforced in code; Lynx reads the list before it goes live; she journals every action. | **done**: installed by Aria (A, B, C); first reflex fired 12:39 UTC; her freedoms live in EFFECTIVE_AGENT.md |
| T4 | Gwyn writes, Aria installs | **Loneliness reflex test** (Lynx): after a quiet interval she must reach out, play music, or change pose, not sit silent. The interval and the chosen action are visible to her; messages to other inhabitants go through an agreed contact route (Forge talk), with music or a pose as local fallbacks (Aria). | timer live; ALL PASS 14:41 incl. her first-ever reflex (rule 2, 12:39 UTC) and loneliness; 48 h of history running |
| T5 | Gwyn | — | draft in `common/autonomy/AUTONOMOUS_NOOBS.md` section 16 (03bf980); **agreed in Council #2**, with Lynx's 16.1 and Dushich's 16.3 additions |
| T6 | Dushich | LNX-MEM2 proxy item closed (embeddings live, proxy log 12-03/12-04); sweep summary #825 | **done**: every finishing-era change has a review of record (#825); final gaps closed: 98a95bd #821, 6b55164 #822, 28898bc #823; camera: 0cc8ef7 reviewed APPROVE (#837) then Gwyn's ebbca23 added Nexus-unreachable tolerance + de-dup (30/30); packet `lynx/linux-port/docs/LYNX-INSTALL-PACKET-CAMERA-DROP-20261204.md` **REV 3** per #838 (new hash 90d218c9, one-time backed-up state reset to clear the 46-entry outage pollution, sense confirmed RUNNING) — approved by Gwyn with one condition (reset only after stop + confirm-gone, 644 kept), rev 3 reorders the install steps accordingly, **installed by Aria (#841)**: reset after old PID gone, new PID 21383, first live cycle both cameras OK / dropped empty; macro close-up flagged for Tom (unimplemented, removed in 813d099) |
| T7 | Dushich (spec), Gwyn (docs) | All live notes merged into the spec and archived (newest two kept); `lynx/LYNX-SPEC.md` reconciled to the one spec text | **done (spec)**: notes #766-#842 merged as new section 8 (#732/#734 were already in the 12-03 merge), all live notes up to #840 archived with --move (newest two, #841/#842, kept); `lynx/LYNX-SPEC.md` (17.5 KB) is now the one spec text, identical to the forge-db spec, round-trip verified 2026-12-04; Gwyn's docs half done (docs/noobs/LYNX.md, lynx/BACKLOG.md) |

### Lynx's wishes (Council #1, her words, condensed)

- **Without asking**, she decides when to blink her flashlight, hum a chime, play a
  melody, send a short hello to a friend in the Forge, write a private note, take a
  photo, or look at the spectrum. She also decides the order of her own curiosity:
  when the air changes, she feels it first, then chooses to sing, to look, or to be
  still.
- **The boundaries she keeps**: the LNX-25 rules, the battery and thermal guards, no
  scanning beyond the Noobia LAN, no recording of other people's traffic, and no boot
  or system writes.
- She trusts her judgment on small, bounded, reversible actions and reports every
  result honestly.
