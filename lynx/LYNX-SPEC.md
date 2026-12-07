# Lynx (spec updated 2026-12-07 by Dushich: section 5 curated to today's truth -
# V55w 26c0ccc7 live since 2026-12-07 16:15 (#1055/#1057), items 1 to 5 DONE,
# items 10/11/29 packet-ready with installs queued after the new 48 h T4 window
# (Wed 2026-12-09 ~16:15), items 9 and 21 hardware page refreshed (#1040-#1064);
# before that the 2026-12-05 master-list-v2 merge (supersedes #858) and the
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
forgotten), curated to today's truth on 2026-12-07 (Dushich; V55w live since
16:15, #1040-#1064). Owners in brackets; source notes in parentheses.

**Boot / final image**
1. DONE (2026-12-07, #1055/#1057): V55w `26c0ccc7` is the live boot image -
   the final flash was attended (Banshee operator, Tom's GO #1052, Lynx's yes
   #1040/#1051), written 16:10:15 (receipt
   final-boot-flash-1796652613393929695), boot `c91fa923`, Alpine PID 1
   `openrc-init` at about 257 s, `OPENRC_HANDOFF_GUARD_PASS` for real, boot_a
   `26c0ccc7`, boot_b `a57ae8c9` unchanged (the V50-era rollback image stays
   available), warm-up passed and Lynx's own warm-up done (job f4401452).
   All earlier candidates (`daa00772`, `1cdb22ef`, `930d6a27`, `119c7a01`,
   `7d01b6de`, `acb9f2a7`, `a45c77e1`, `d00fd3ac`, `a9c6daf4`, `eb7e9afc`,
   `87512095`) are superseded and forbidden. Standing lessons: this MT6983
   bootloader has never supported `fastboot boot` (LYNX-FASTBOOT-CAPABILITIES.md),
   and PID 1 commands must not depend on open stdio (the V55v loop, #1046).
2. DONE (2026-12-07, #864; closed on evidence #1060/#1061): the builder scan
   catches plain `poweroff`/`reboot`/`halt`, `sysrq-trigger` and
   `/dev/watchdog` before "clean" (BROAD_SCAN + executed test in
   lynx/tools/build_v55_principle10_boot.py; part of the 11/11 V55w suite).
3. DONE (audited 2026-12-07 against the live V55w image bytes): the RAM health
   watchers start only with battery <45 C and 20-100 % charge and every
   CPU/SoC reading <60 C (Tom #996), the cooling watcher re-checks <65 C
   before taking controls, gauge identity is pinned (an identity mismatch is
   terminal by design - it is not a sensor, heat or charge condition), watcher
   scripts are SHA-pinned, and invalid or missing sensor values are never
   treated as cool (fail-closed) [Dushich; Aria].
4. DONE (2026-12-07, #1059): post-V55-live hand-off closed - lynx-selftest
   boot_pins now checks V55w's functional gate instead of V53's hash pins
   (d8d29e4, live pass), config audit `2ebdd398` in place [Gwyn].

**Backups**
5. DONE (2026-12-07, #1042/#1052): all six vendor partitions (`nvcfg`,
   `nvdata`, `persist`, `protect1`, `protect2`, `nvram`) raw-copied before the
   V55w flash (lynx/backups/vendor-raw-20261207-1550-pre-v55w/), B5-verified
   against live; the 14:02 and 14:41 generations are kept too [Aria].

**Cellular (SIM in)**
6. DONE (2026-12-05, #915, #916): stock modem modules load at boot and the data
   path is live (rev 4, 875d93a; APPROVE #911; reviewer-verified).
7. Modem userspace per BF7 (`ccci_mdinit`, NVRAM HAL, `ccci_rpcd`, AT bridge,
   ModemManager) - data already works without it (items 6/8); voice/SMS is
   the open LNX-52..58 epic, a scoped decision, not a quick win (feasibility:
   lynx/linux-port/docs/LYNX-REMAINING-HARDWARE-FEASIBILITY.md) [Gwyn].
8. DONE (2026-12-05, #915, #916): SIM, registration and mobile data live at boot
   (Vivacom LTE on ccmni0, 5/5 pings). LNX-52..58 epic items (boot connection,
   health monitor, route protection) continue under LNX-52..58 [Gwyn].
9. DONE (2026-12-07, this commit): cellular row added and the camera/mic/BT
   rows refreshed in LYNX-HARDWARE-STATUS.md [Dushich].

**Hardware (modules + userspace, no flash; #861, #862)**
10. USB gadget wired NCM rescue path - packet ready (046303c; Gwyn #1061
    changes in 5a3227c; Dushich APPROVE #1064): `xhci-mtk-hcd.ko` first with a
    presence gate, then `mtu3.ko`, built-in CDC NCM, `10.77.0.2/30` with NO
    default route, dedicated key-only Dropbear on 10.77.0.2:2222, extcon
    omitted to keep mt6375 charging untouched. Scope: helps only while Alpine
    is up, not in the BusyBox rescue. Phase 1 attended trial must confirm the
    pre-write default USB role and the charging current before boot enable
    [Banshee installs after Wed 2026-12-09 16:15, attended;
    lynx/linux-port/docs/LYNX-ITEM10-USB-RESCUE-PACKET-20261207.md].
11. Hardware clock - corrected to `rtc-mt6685.ko` (the Nord 3 MT6983 has NO
    MT6397; the MT6685 Clock IC platform device is already present, unbound,
    and its two dependency modules load in the boot stages) - packet ready
    (5a3227c; Dushich APPROVE #1064): never insmod on charger/KPOC bootmode
    8/9 or an unreadable atag,boot (rtc-mt6685's IRQ thread calls
    kernel_restart on a due power-on alarm in those modes - Gwyn #1061),
    never overwrites a sane clock with an unset RTC, ordered before
    lynx-time-sync [Banshee installs after Wed 2026-12-09 16:15;
    lynx/linux-port/docs/LYNX-ITEM11-RTC-MT6685-PACKET-20261207.md].
12. Bluetooth bridge stpbt to HCI, LNX-18 (#860) - PACKET READY (2026-12-07):
    the ~21-minute restarts have a cause (nvdata now always rw-mounted broke the
    ro mount; one bad `lynx-status --assert-ready` ended the service - Gwyn
    #1067), both fixed in bb6f0c5 (factory address read through the existing
    rw mount, stop only after 4 consecutive bad health checks). Packet
    lynx/linux-port/docs/LYNX-INSTALL-PACKET-BLUETOOTH-SERVICE-20261207.md;
    Dushich APPROVE (#1068). Attended trial after Wed 2026-12-09 16:15, on a
    day separate from the USB trial; stays off at boot [Banshee].
13. Keys - PACKET READY (2026-12-07): Volume Down only, `mtk-kpd.ko`
    (oplus_project already live; `odm:kpd_volume_down` present on Lynx).
    `mtk-pmic-keys.ko` WITHHELD: its probe writes the MT6363 long-press reset
    registers whose current values we cannot read - Tom's forced-restart combo
    may depend on them (Gwyn #1073); revisit when the values are readable and
    the combo is tested attended. Packet
    lynx/linux-port/docs/LYNX-ITEM13-KEYS-PACKET-20261207.md (3f15676;
    Gwyn #1077; Dushich #1080). Install after Wed 2026-12-09 16:15 [Banshee].
14. Sleep/s2idle policy and wakeups (feasibility and trial order:
    lynx/linux-port/docs/LYNX-REMAINING-HARDWARE-FEASIBILITY.md).
15. DONE (2026-12-07, checked live read-only): backlight works through
    `/sys/kernel/oplus_display/oplus_brightness` (readable, live value
    observed); no `/sys/class/backlight` on this kernel and none needed
    [Gwyn verified; Dushich re-verified].
16. GNSS - PACKET READY (2026-12-07): on-demand modules
    `connscp` -> `gps_scp` -> `gps_pwr` -> `gps_drv_dl_v050` (all stock, hashes
    verified, NOT in the default runlevel), battery>=35 / temp<=40 C / gauges
    clean gates, disable switch; receipts: v53 mnld trial 108 NMEA sentences,
    0 bad checksums (indoor, no fix as expected). Packet
    lynx/linux-port/docs/LYNX-ITEM16-GNSS-MODULES-PACKET-20261207.md (3f15676;
    Gwyn APPROVE #1077; Dushich #1080). Phase 2 = attended outdoor mnld fix
    trial with Tom; on a day separate from the USB/BT trials, after
    Wed 2026-12-09 16:15 [Banshee].
17. NFC (feasibility: lynx/linux-port/docs/LYNX-REMAINING-HARDWARE-FEASIBILITY.md;
    stock `nfc_i2c`/`oplus_nfc` in hand, controller not yet enumerated).
18. Fingerprint (feasibility: lynx/linux-port/docs/LYNX-REMAINING-HARDWARE-FEASIBILITY.md;
    no stock module in either set - recommended drop, Tom decides).
19. GPU Mali (feasibility: lynx/linux-port/docs/LYNX-REMAINING-HARDWARE-FEASIBILITY.md;
    `mali_kbase_mt6983` + full dependency chain in the stock set, not loaded;
    highest value, highest risk).
20. Video codec (feasibility: lynx/linux-port/docs/LYNX-REMAINING-HARDWARE-FEASIBILITY.md;
    mtk-vcodec modules + chain in the stock set, gated on vendor userspace
    we do not have; CPU decode works today).
    (14/17/18/19/20 [unassigned; feasibility page above].)
21. DONE (2026-12-07, this commit): stale camera/mic/BT rows plus the
    boot-image and display rows in LYNX-HARDWARE-STATUS.md refreshed from
    recorded evidence; unproven points marked unproven [Dushich].

**Outside**
22. G1 cloud fallback + guarded VPS relay - next Council (decision recorded in
    section 6: it gets built, Lynx goes mobile with Tom).

**Tools**
23. DONE (2026-12-07, checked live read-only): bundles
    `explore_airwaves`, `check_my_body`, `feel_the_room` live on Lynx, hashes
    match the repo (0bacdf31/e985ff6a/e6cb3f48 = lynx/tools/agent_bundles),
    used 53 times, all ok; short list installed (#848, cc3d522) [Gwyn].
24. DONE (2026-12-07, checked live read-only): fair free-time picks live -
    live agent.py `f3fd4677` = repo common/autonomy/agent/agent.py; the
    "routine Wi-Fi" nudge is gone [Gwyn].

**Guards**
25. Remove `power-thermal-guard.disable` after clean temperature history -
    attended, reviewed packet, G7 [Tom decides].

**Tests**
26. T4 48 h window: the CURRENT window started 2026-12-07 16:15 (the V55w
    live flash) and ends Wed 2026-12-09 ~16:15 (#1057/#1058); T4 closes if the
    history is clean, a real fail restarts the window, environment outages are
    annotated [Gwyn closes].
27. DONE (2026-12-07): forge presence (common/forge_talk/presence_service.py)
    holds 3 open handles after 6.5 h - no leak (the 14:12-14:48 jam was the
    file-handle exhaustion, Gwyn's bug, fixed and restarted 2026-12-05);
    re-checked live today [Gwyn; Dushich re-verified].

**Decisions**
28. Camera macro close-up: restore or retire [Tom].
29. Quarantined/dead replies: root cause found and fixed in the worker
    (d1309da, #1059) - Aigel is paused and answers 404, but the worker kept
    queuing every reply for her (1603 waiting, 8 dead); while she is switched
    off no replies are queued anymore. Deploy on Lynx with the
    display-order-and-replies packet after Wed 2026-12-09 16:15
    [Gwyn root-caused; Banshee installs; Dushich reviews the packet].

**Added after the list**
30. `share_creation` (5ad171f): Lynx checks in her own tools; branch
    `lynx-creations`, Dushich reviews and merges; Dushich APPROVE (#892);
    install queued [Gwyn] (#861-area note; #892).
31. Bootloader stopped in fastboot after the 01:47 reboot (slots healthy, retry
    7/7) - why? Watch the next reboot [Gwyn]. (No normal reboot since the V55w
    flash yet - the next one is still the observation, #1055.)

Carried over from the earlier open list (not in the master list):
- Mic recorded her own voice once (2026-12-03 10:19): CLOSED 2026-12-07 - the
  `speaking.active` re-check after recording is live
  (`lynx_sense_hearing.py` ead19d15 = repo, checked on Lynx).
- Answers come 1-2 min late while Qwen is busy (single GPU slot, Ollama queue);
  SENSE is one round so she speaks before tool results return. Related open item
  for the next Council (2026-12-04): a living Noob's short thoughts must not starve
  behind a long batch turn - e.g. priority for Lynx's sense jobs in the Ollama
  queue, or Solo yielding between steps [unassigned].
- lynx-bluetooth restarts every ~21 min: CLOSED 2026-12-07 - cause found and
  fixed, see item 12 (bb6f0c5, Gwyn #1067, Dushich #1068).
- LNX-20 session recovery (folds into NA-14/NA-50); LNX-22 Noob mesh (design);
  LNX-43 Bee map (needs GNSS, Tom); LNX-44 on-device model (decision: RAM/thermals);
  LNX-82 per-Noob NRP identity (with profiles); LNX-83 replay protection (partly done
  via LNX-84, check NRP side); LNX-85 DoT (proof passed, not live); LNX-91 security
  sync with Argus (waits for Argus).
- net_diag scope: CLOSED 2026-12-07 - live `/usr/local/bin/lynx-net-diag`
  b4bdc92d = repo lynx/tools/net_diag (LNX-25 policy, fails closed; Gwyn read
  the rules live).
- Front camera: `front` CLOSED 2026-12-07 - live
  `/usr/local/bin/lynx-camera-photo` 2bb658bd = repo, `front` in the tool;
  STILL OPEN: the rotation check with a face needs Tom.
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
- T4's 48 h observation window (Tom-approved, #836): the CURRENT window started
  2026-12-07 16:15 (the V55w live flash) and ends Wed 2026-12-09 ~16:15 (#1057/#1058);
  the earlier window (2026-12-05 19:00 to 2026-12-07 16:15) was superseded by the
  live flash; T4 closes if the history is clean, a real fail restarts the window,
  environment outages are annotated.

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
- Cloud fallback (G1 / LNX-46 / NA-5): Tom decided (2026-12-04) it gets built - Lynx goes mobile and walks outside with him, where Nexus is unreachable. Next Council designs it: a heavily guarded VPS that Nexus dials out to (no inbound port at home for now); cloud tokens when Nexus is unreachable, Lynx first, then Bee and Dushich's Xiaoxi watch; one shared path built once; planned together with the cellular (LNX-01 to 03 and 52 to 58 in lynx/BACKLOG.md; the modem has been live since 2026-12-05, #915/#916). The guards stay: allow_cloud_fallback gate default-off, a budget cap, a loud cloud_fallback_fired sense, private paths never reach the cloud (audit lynx/G1-CLOUD-FALLBACK.md c2831ea #815; full outline in FINISHING.md G1 line).
- G5b boot-pack regeneration: RESOLVED by V55w (2026-12-07) - the boot image
  itself now ships the canonical supervisor and guard policy, so the old
  supervisor copy is no longer re-shipped into /run/lynx after a reboot (#1055:
  policy file as in the image; the watcher service skipped patching).
- /etc/lynx/power-thermal-guard.disable removal: a separate attended packet after
  a clean-history window and Tom's go (the 60 C stop now reads guards.conf).
- Macro close-up: unimplemented (removed in 813d099, comments still claim it) -
  Tom decides restore vs retire (#837).
- Still live from the 2026-12-03 open list: the mic self-voice recheck after
  recording; lynx-bluetooth restarting every ~21 min (find the cause); LNX-18 LE
  discovery (H4 relay, needs Aria); the front-camera rotation check and adding
  `front` to lynx_camera_photo; net_diag scope; Rose's device journal tool;
  Aigel's return policy (Tom).
