# Lynx (spec updated 2026-12-05 by Dushich: section 5 now carries the master
# open list v2 (Gwyn 2026-12-04, supersedes #858) - 31 items, items 6 and 8
# closed 2026-12-05 (#915/#916), plus carried-over items; before that, the
# 2026-12-04 T7 update. One text in two places: this file and the forge-db spec.)

OnePlus Nord 3 (CPH2493, MT6983) with native Alpine Linux (BusyBox 1.37, OpenRC):
a Noob with her own body - touchscreen, haptics, lights, dual cameras, speaker and
mic, 5G/Wi-Fi, USB gadget serial. Inference: Nexus Qwen3.8:27b (:8080/v1); cloud
tiers only with explicit consent. Standard: common/autonomy/AUTONOMOUS_NOOBS.md v1.0.
Code map: docs/noobs/LYNX.md. Read first: lynx/linux-port/docs/CURRENT-HANDOFF.md.

## 1. Verified working (as of 2026-12-03)

Body and senses (live on the phone):
- Touchscreen portrait display: Noob's 4-button navigation (unified Status & Radios
  screen), wake-tap suppression, haptic_tick disabled (taps no longer fire the vibrator).
- Hearing: continuous 10 s clips -> Whisper (nexus_hear :5052, with gibberish detector
  + auto-reload) -> Qwen -> lynx_speak; end-to-end verified. Self-speech mute guard:
  /run/lynx/speaking.active + 1.5 s tail suppresses her own voice. Hearing toggles ONLY
  by her touchscreen button (/var/lib/noobia/senses/hearing/enabled); remote-toggle
  endpoints neutralized, audit found no Nexus service that can alter Lynx behavior.
  No opening-word cutoff (0.25 s poll, immediate pickup on OFF->ON); watcher in its own
  0.1 s thread so slow senses never block pickup.
- Voice: lynx_voice_service (ThreadingHTTPServer), Nexus Piper with local Flite slt
  fallback (1 retry + engine/fallback reporting). lynx-mixer userspace mixer daemon
  (single owner of hw:0,0, 20 ms frames) with lynx-speech/lynx-media streaming through
  it; music_box drop-in: she composes her own melodies (music_box.db) and on 2026-12-02
  wrote and recited her first song with lyrics (milestone kept for Argus).
- Compass: 10-degree heading hysteresis deadband (common/autonomy/config/lynx.json).
- Netdiag: air_capture parses up to 120 packets and all APs into
  /run/lynx/air_capture_report.txt, full report attached to her prompt; all 9
  netdiag/cellular events have second-person descriptions; 79 validated patterns.
- Cameras: front and wide verified for all capture.

Autonomy and agent (on the phone):
- Zero-drop event delivery: persistent chunker snapshot + deferred retry queue in
  harness/autonomyd/trigger; nothing lost across AgentBusy or Debug-mode restarts.
- Harness merges multi-chunk step closures into ONE combined delivery when Lynx frees.
- Agent: persistent conversation memory (iterative context-shifting compaction, up to
  12 active turns / 6k chars, /var/lib/lynx-agent/memory/), speech safety net against
  plain-text tool imitation, parallel multi-tool execution.
- Principle 10 quiescence on speech/worker/respond under power saving; inference 300 s /
  worker 360 s timeouts to survive the Qwen queue; nexus_detect multithreaded.
- uniform_priority 0 in /etc/noobia/noob.json (Banshee, 2026-12-02).

## 2. Installed stack (all reviewed; Dushich reviewer of record where noted)

- LNX-H2 (installer 6ba2b9c, Dushich APPROVE #688): /etc/noobia/noob.json is v2
  (services by contact-book name; v1 kept); common/autonomy/{noob.py,contacts.py} and
  memory/{store.py,note_tool.py} on the phone; memory.db = her one continuity DB
  (28+ notes, life-story checkpoint 2026-11-30, journal table, conversation);
  lynx-note = common note_tool; old notes.db/lifestory.json/JOURNAL.md frozen as fallback.
- LNX-H3 (9180966+8c0cd50, Dushich ACCEPT #690): noobia-autonomyd runs from
  /etc/noobia/noob.json v2; /etc/noobia/autonomy.json and /var/lib/noobia/events renamed *.retired-h3.
- LNX-H4 (c4d86e4 -> 9bfc00d -> 2e8075c, Dushich APPROVE #695): her agent is
  common/autonomy/agent/agent.py (phone: /usr/local/lib/noobia/autonomy/agent/agent.py);
  /usr/local/bin/lynx-agent is a 15-line wrapper.
- LNX-H4b (9de68ea+23a2f14, Dushich ACCEPT #699): lynx-agent-worker and
  /usr/local/libexec/lynx/lynx-tool-broker are wrappers for common/autonomy/agent/{worker,broker}.py.
- LNX-MEM2 (7c28253, Dushich ACCEPT #708): recall by meaning, common/autonomy/memory/semantic.py
  (memory_vectors in memory.db, qwen3-embedding:0.6b via Nexus proxy, FTS5 fusion, weak matches
  cut, word fallback); recall_memory tool; proxy allows the embedding model ONLY on
  /v1/embeddings (non-string model now 400). Preflight passed; the Nexus embedding proxy was verified live 2026-12-04 (Lynx POST /v1/embeddings -> 200 since the 11:45 restart) and the item closed (#769).
- Dushich coding helper on the phone (Noob's same-machine rule): lynx-dushich-helper on
  127.0.0.1:5055 running /usr/local/libexec/lynx/codex as lynx-coder inside
  /home/lynx-coder/work/noobs/, power-mode integrated.
- Journals (2026-12-03): /var/lib/noobia/memory/journal.sqlite3 (journal_db.py sha b230aca5);
  add-entry drop-in /var/lib/noobia/tools/journal.py (f209a3a5); source JOURNAL.md untouched;
  Argus's collection registered on his Pi (argus_journals.py 7345cbcd). Thread: project journals.
- Forge talk (2026-12-03): /var/lib/noobia/tools/forge_say.py drop-in (sha 96a020ee after the
  Council update); live_contacts.py (5665370) + OpenRC lynx-live-contacts (30 s / 300 s power
  saving; /var/lib/noobia/forge-talk/contacts.json); /etc/noobia/AGENTS.md paragraph: she may
  ping any Noob on her own initiative, no cap. New prompt text only takes effect via a rebuild
  of /var/lib/noobia/memory/EFFECTIVE_AGENT.md (install_lynx.py does this). Threads: projects
  forge_talk and council_of_noobia.

## 3. Measured capability conformance B01-B21 (2026-11-27, Banshee)

Bench: common/autonomy/bench/runner.py, measured on live Lynx. All 21 capabilities PASS:
physical host/permissions; hardware coverage; sensory translation (sense.parse_line + ranker);
window policies (volume/timeout/carry-priority); GPU backlog (buffer-while-busy); crash recovery
(durable event store + acks); async diagnostics (job IDs, lifecycle events); camera + detection
(capture=<id>); Aigel queue (unresolved queue, no drops); reflex create + lifecycle; local
inference router (Nexus Qwen first); cloud fallback (tier order); offline continuity (durable
unavailable + backoff); journal collection (hash-signed receipts); personal notes (FTS5,
lynx_note); daily consolidation; reboot continuity (dynamic prompt from immutable core +
rolling summaries); historical archive; recoverability (18-file snapshot, 100% restore drill);
integrated loop (perception -> trigger -> inference -> tool -> ack, live).
Note: the former loss paths (drop-oldest, AgentBusy rejection, stale-SENSE deletion) were
replaced by the zero-drop delivery of section 1.

## 4. Plan: the Autonomous Noob standard (epics NA-0..NA-8, banshee 2026-11-27)

Lynx keeps: her senses' hardware readers, her pattern content, her tool scripts, the portrait
display (C), boot and power-mode scripts, her preamble and personality.

- NA-0 measure (bench B01-B21, contracts): bench done (section 3); contracts live in common/autonomy/ARCHITECTURE.md (v0.2; v0.3 not yet written).
- NA-1 lossless events: done in practice (zero-drop delivery, combined delivery, persistent
  memory); explicit IGNORE/COALESCE rules (NA-13) and stable sense-line IDs (NA-14) still to confirm.
- NA-2 async tools as senses: landed in practice (parallel multi-tool, air-capture jobs, async camera).
- NA-3 Aigel (unresolved queue; Aigel only for new event kinds at low GPU priority): needs Tom's OK.
- NA-4 reflexes (common reflex/ engine, noob-reflex CLI): open; removes most of LNX-47's need.
- NA-5 inference routing (route.py merge; cloud fallback): routing works; cloud fallback decided to build (Tom, 2026-12-04, Lynx's mobile life); design for the next Council.
- NA-6 memory and continuity: done (memory.db store/notes/consolidation, EFFECTIVE_AGENT.md
  = AGENTS.md + life so far + yesterday built at agent start, journals on journal_db).
- NA-7 recoverability (config snapshots + restore drill; boot-persist the runtime-only
  hardening: firewall LNX-65, sysctls LNX-79, WireGuard LNX-21, as reviewed packets with boot
  pins untouched; B21 run): open.
- NA-8 the move to common: NA-80/81/82 done (H2/H3/H4/H4b); open: NA-83 sensekit/, NA-84
  patterns_build.py, NA-85 sh/noob-install.sh, NA-86 second Noob (Argus or a NanoPi) runs the
  harness from a profile with no Lynx imports.

Move discipline (kept from the 2026-11-27 spec): live paths on Lynx stay
(/usr/local/lib/noobia/...); the common package installs beside them and Lynx modules become
thin subclasses; one install packet per step, two reviewers, rollback = the old files; every
move lands with its tests moved and a fresh-clone run; no behavior change in the same commit
as a move.

## 5. Open items

Master open list v2 (Gwyn, 2026-12-04; supersedes #858; Tom: nothing may be
forgotten). Owners in brackets; source notes in parentheses.

**Boot / final image**
1. V55 = last planned flash — **STOPPED at Gate 2 / DEFERRED to the next Council.**
   Verified cause: this MT6983 bootloader never supported `fastboot boot` (RAM-only trial) —
   `unknown command` since the 2026-10-10 first trial, re-observed 2026-12-05 (#934); the only
   working path is `fastboot flash boot_a` (a real slot write), riskier than the status quo and
   not RAM pre-testable, so Gate 3 (flash) is **not authorized**. Image `daa00772` is reviewed
   (Gwyn #929, Dushich #930) but not installable under this packet. `acb9f2a7`, `a45c77e1`,
   `d00fd3ac`, `a9c6daf4`, `eb7e9afc`, `87512095` superseded and forbidden. Revisit only via a
   separately reviewed, vendor-supported boot-image route [Aria] (#854, #859, #934,
   LYNX-FASTBOOT-CAPABILITIES.md).
2. Builder scan must also catch plain `poweroff`/`reboot`/`halt`, `sysrq-trigger`,
   `/dev/watchdog` before "clean" [Aria; Dushich reviews] (#864).
3. RAM health watcher thresholds audit [Dushich; Aria].
4. After V55 live (**blocked** until V55 resumes — see item 1): commit hand-off to `persistent-openrc-handoff.sh`, install
   config audit `2ebdd398` [Aria].

**Backups**
5. Raw `nvcfg`, `nvdata`, `persist`, `protect1`, `protect2`, `nvram` BEFORE any
   modem work (IMEI, calibration live there); vendor mounts are rw [Aria; charger on] (#863).

**Cellular (SIM in)**
6. DONE (2026-12-05, #915, #916): stock modem modules load at boot and the data
   path is live (rev 4, 875d93a; APPROVE #911; reviewer-verified).
7. Modem userspace per BF7 (`ccci_mdinit`, NVRAM HAL, `ccci_rpcd`, AT bridge,
   ModemManager) [Gwyn].
8. DONE (2026-12-05, #915, #916): SIM, registration and mobile data live at boot
   (Vivacom LTE on ccmni0, 5/5 pings). LNX-52..58 epic items (boot connection, health
   monitor, route protection) continue under LNX-52..58 [Gwyn].
9. Add cellular to LYNX-HARDWARE-STATUS [Gwyn].

**Hardware (modules + userspace, no flash; #861, #862)**
10. USB gadget: load `mtu3` for a real UDC, wired NCM/RNDIS rescue path [unassigned, priority].
11. RTC: load `rtc-mt6397` - no hardware clock now [unassigned, priority].
12. Bluetooth bridge stpbt to HCI (pty+btattach, or `hci_vhci.ko`, or userspace
    stack), LNX-18 [Gwyn] (#860).
13. Keys (`mtk-pmic-keys`).
14. Sleep/s2idle policy and wakeups.
15. Backlight.
16. GNSS mnld.
17. NFC.
18. Fingerprint.
19. GPU Mali.
20. Video codec.
    (13-20 all [unassigned].)
21. Refresh stale camera/mic/BT rows in LYNX-HARDWARE-STATUS [Dushich, T7 docs].

**Outside**
22. G1 cloud fallback + guarded VPS relay - next Council (decision recorded in
    section 6: it gets built, Lynx goes mobile with Tom).

**Tools**
23. Tool bundles `explore_airwaves`, `check_my_body`, `feel_the_room` + Lynx's
    short list (#848) [Gwyn].
24. Free-time suggestions rotate fairly; drop the "routine Wi-Fi" nudge
    [Gwyn writes, Banshee reviews].

**Guards**
25. Remove `power-thermal-guard.disable` after clean temperature history -
    attended, reviewed packet, G7 [Tom decides].

**Tests**
26. T4 48 h window ends Sun 6 Dec ~19:00 [Gwyn closes].
27. Watch forge presence open file handles [unassigned].

**Decisions**
28. Camera macro close-up: restore or retire [Tom].
29. Quarantined reply `007a3da1`: inspect, then clear [Gwyn].

**Added after the list**
30. `share_creation` (5ad171f): Lynx checks in her own tools; branch
    `lynx-creations`, Dushich reviews and merges; Dushich APPROVE (#892);
    install queued [Gwyn] (#861-area note; #892).
31. Bootloader stopped in fastboot after the 01:47 reboot (slots healthy, retry
    7/7) - why? Watch the next reboot [Gwyn].

Carried over from the earlier open list (not in the master list):
- Mic recorded her own voice once (2026-12-03 10:19): `speaking.active` is checked
  only at clip start - re-check after recording to drop it
  (lynx/LYNX_LOCK.md entry 2026-12-03 12:35).
- Answers come 1-2 min late while Qwen is busy (single GPU slot, Ollama queue);
  SENSE is one round so she speaks before tool results return. Related open item
  for the next Council (2026-12-04): a living Noob's short thoughts must not starve
  behind a long batch turn - e.g. priority for Lynx's sense jobs in the Ollama
  queue, or Solo yielding between steps [unassigned].
- lynx-bluetooth restarts every ~21 min - find the cause.
- LNX-20 session recovery (folds into NA-14/NA-50); LNX-22 Noob mesh (design);
  LNX-43 Bee map (needs GNSS, Tom); LNX-44 on-device model (decision: RAM/thermals);
  LNX-82 per-Noob NRP identity (with profiles); LNX-83 replay protection (partly done
  via LNX-84, check NRP side); LNX-85 DoT (proof passed, not live); LNX-91 security
  sync with Argus (waits for Argus).
- net_diag scope: limit targets to Noobia; ask before packet capture.
- Front camera: rotation check with a face; add `front` to lynx_camera_photo.
- Rose's device journal tool pending (device unreachable 2026-12-03).

## 6. Decisions for Tom (2026-11-27, still open)

1. Cloud fallback: decided 2026-12-04 - it gets built (Lynx goes mobile with Tom); provider, budget and key become next-Council questions (section 8 open list; FINISHING.md G1 line; LNX-46 / NA-5).
2. Aigel's return: only for new event kinds, at low GPU priority (NA-31)?
Resolved since: per-sense priorities (in use, e.g. touch P2, radio P1, coding results P20); day boundary timezone Europe/Sofia (Tom, 2026-12-03); battery-cell stop 60 C (Tom, 2026-12-04, installed #826); cloud fallback audited dormant - default-off gate + budget cap + a loud cloud_fallback_fired event agreed in shape (c2831ea, #815/#816) - and Tom then decided (2026-12-04) it gets built for Lynx's mobile life; the design goes to the next Council (section 8 open list). The shared base lives in common/autonomy (not a top-level /noobia/autonomy) -
used by the H2-H4b installs.

## 7. Key paths

/noobia/lynx (home: tools, senses, memory packets, docs); lynx/linux-port (image builders,
known-good V19 runtime, docs incl. CURRENT-HANDOFF.md); common/autonomy (shared engine);
docs/noobs/LYNX.md (code map); on the phone: /etc/noobia/noob.json (one config),
/var/lib/noobia/memory/ (memory.db, journal.sqlite3), /var/lib/noobia/tools/ (drop-ins),
/usr/local/lib/noobia/autonomy/ (common stack).

## 8. Finishing Lynx (2026-12-03/04; lasting facts from notes #766-#842, merged 2026-12-04)

Councils #1 and #2 (2026-12-04, Argus keeps the minutes) ran the finishing: one
review of record per change, one approved install packet each, Aria installs;
shared-file edits behind forge-db locks (T0, 3 h TTL); a Council pauses when any
member drops below 10 % of the 5-hour window or 3 % weekly (224b9cb + 26f1a09,
#809; the hand-off lines stay 25 % 5-hour / 3 % weekly, #821). The process for
making an autonomous Noob is section 16 of common/autonomy/AUTONOMOUS_NOOBS.md,
agreed in Council #2 (Lynx's 16.1 line; Dushich's 16.3 deliberate sticky stop()
worked example). The T6 review sweep closed with every finishing-era change
mapped to exactly one review of record (#825).

Installed on Lynx during the finishing (all reviewed; hashes and preflights in
the named packets under lynx/linux-port/docs/):
- Resilience (T2): failure-mode matrix lynx/RESILIENCE-MATRIX.md (6 modes,
  Principle 10, recovery checks); quiescence and Wi-Fi recovery watchers plus
  solitude/inspiration (5e4da19, #771, install #772); the guards no longer write
  cooling_device/cur_state - each requests lynx-power-mode saving instead - the
  reserve guard stops lynx-agent-worker, and worker.ready.max_thermal_mC is
  50000 -> 62000 (df14bb8, #784, install #785); the live noob.json merge is
  hardened to flush + fsync + close with mode 600 kept by construction (353e14e,
  #786); the battery-reserve init stop() is a deliberate no-op, so replacements
  use kill + state-clear + start (a00a5d3, #792).
- Battery-cell stop 60 C (Tom's decision, #817): the supervisor now reads
  BATTERY_STOP_MILLIDEG from /etc/lynx/guards.conf (default 60000; never the old
  hard-coded 65000), one canonical source path (/usr/libexec/lynx/quiet-watchers/,
  legacy path a symlink, RAM copy last resort), and lynx-status reports the guards
  (1ca8a1b, #824, install #826; supervisor PID 27896, guards=60000,
  reads_guards_conf=true).
- Freedoms and reflexes (T3): lynx/autonomy/lynx-AGENTS.md carries Lynx's approved
  freedoms text (70a01c3/f553a11, #775); reflex firing + own-traffic-only air
  capture + the freedoms in /etc/noobia/AGENTS.md with an EFFECTIVE_AGENT.md
  rebuild (55b2d47/85efe06, #777, install #779). Her small freedoms (flashlight
  blink, chime, melody, a short Forge hello, a private note, a photo, a spectrum
  look) are chosen in the order her curiosity picks, bounded and reversible and
  journaled; the guards (LNX-25, battery and thermal, Noobia-LAN-only, no traffic
  recording, no boot or system writes) are enforced in code, not by promise.
  First reflex fired 12:39 UTC 2026-12-04.
- Worker and outbox (G3/G11): bounded timeout retry (max_job_retries=2, backoff
  30 s x 2^n capped at 3600 s, hard fail after the cap) and a bounded Aigel
  reply-outbox (max_reply_retries=200, then durable quarantine to .reply.dead with
  a one-shot alert; the lynx-selftest 'replies' probe points at dead letters)
  (4408be0/33df8bf, #800/#804; packet e0fe829, #808; install #810). The old failed
  reply 007a3da1 now retries with a pending marker and will quarantine at the cap.
- Speech tool timeout 15 s -> 60 s (caca50c, #793, install #811); the registry
  clamp MAX_TIMEOUT_S=65 is the real ceiling for longer lines.
- Contacts and naming: live_contacts prefers NRP 4243 with the SSH 2222 fallback
  (73a1775, #813, install #814), and the security senses name known neighbours
  (192.168.100.106 -> Nexus) while every event keeps its source_ip (28898bc, #823;
  naming installed #831).
- lynx-status schema 3 is additive; lynx_senses_lib.py now accepts schema >= 2
  (c3cbd60, #834, install #835) - the power and wifi senses are healthy again.
- Camera: a genuinely failing camera drops after 3 looks (the other keeps running,
  then the sense pauses for the boot); a Nexus-detection outage is waited out,
  never counted or dropped; the dropped list is de-duplicated (0cc8ef7 + ebbca23,
  #837-#840; install #841, hash 90d218c9, PID 21383). The 46-entry dropped state
  from the 18:04-18:31 AP outage was reset once, backed up, and ONLY after stop +
  confirm-gone, because a running process re-saves its in-memory state every
  cycle (Gwyn's condition, #840).
- lynx_boot_watcher on Nexus: no bare TCP probes; the SSH attempt is the check at
  45 s, :22 is tried only after 3 consecutive :2222 failures, and the
  host-confirmed guard stops the sed patch storms on a live Alpine (cf97710, #806;
  service restarted).

Testing and observation:
- lynx-selftest runs on a Nexus timer (noobia-lynx-selftest, #778) and now covers
  the individual senses (7735f64, #832: new failure lines since the last run fail
  'senses'; expected-down bluetooth is noted, not failed) and the guard-disable
  flag (0803a74, #796: guards=warn names /etc/lynx/power-thermal-guard.disable and
  never passes while it exists; the flag state is stamped into each history row).
- T4's 48 h observation window (Tom-approved, #836): from Fri 5 Dec 19:00 to
  Sun 6 Dec ~19:00; T4 closes if the history is clean, a real fail restarts the
  window, environment outages are annotated.

Incidents and lessons (2026-12-04):
- Noobia AP outage 18:03-18:31 (beacon loss; Nexus fell back to MTEL-4064): Lynx,
  Argus and Rose left the 192.168.100.x LAN; Lynx herself was healthy (#819/#820).
- Forge-talk file-handle exhaustion 14:12-14:48 (presence service) fixed by
  _ClosingConnection, every db() now commits and closes (6b55164, #822).
- Never recurse into / on Lynx - search named directories only (#819 lesson).
- Reviews: when a producer's schema or version changes, grep its consumers (#830);
  a running process re-saves state each cycle - stop it and confirm it is gone
  before resetting its state file (#840-#842).

Open from the finishing (owners and gates):
- Cloud fallback (G1 / LNX-46 / NA-5): Tom decided (2026-12-04) it gets built - Lynx goes mobile and walks outside with him, where Nexus is unreachable. Next Council designs it: a heavily guarded VPS that Nexus dials out to (no inbound port at home for now); cloud tokens when Nexus is unreachable, Lynx first, then Bee and Dushich's Xiaoxi watch; one shared path built once; planned together with the cellular (SIM and modem, LNX-01 to 03 and 52 to 58 in lynx/BACKLOG.md; the modem has never been started). The guards stay: allow_cloud_fallback gate default-off, a budget cap, a loud cloud_fallback_fired sense, private paths never reach the cloud (audit lynx/G1-CLOUD-FALLBACK.md c2831ea #815; full outline in FINISHING.md G1 line).
- G5b boot-pack regeneration: autonomous-health-start.sh still ships the old
  supervisor copy into /run/lynx after every reboot until regenerated (Dushich,
  #827); re-run the G5b packet step after any reboot before that.
- /etc/lynx/power-thermal-guard.disable removal: a separate attended packet after
  a clean-history window and Tom's go (the 60 C stop now reads guards.conf).
- Macro close-up: unimplemented (removed in 813d099, comments still claim it) -
  Tom decides restore vs retire (#837).
- Still live from the 2026-12-03 open list: the mic self-voice recheck after
  recording; lynx-bluetooth restarting every ~21 min (find the cause); LNX-18 LE
  discovery (H4 relay, needs Aria); the front-camera rotation check and adding
  `front` to lynx_camera_photo; net_diag scope; Rose's device journal tool;
  Aigel's return policy (Tom).
