# Lynx: the living spec (2026-12-10)

Drafted by Helper Dushich from the old spec, all 246 live notes #841-#1106, a live inventory, and the feasibility page; checked and
corrected by Gwyn, with the Lynx notes up to #1151; repetitions removed 2026-12-09 (each fact has one home, other places point to it). One text in two places: lynx/LYNX-SPEC.md and forge-db (`forge-db project spec lynx`).
The merged notes are in the archive (`forge-db note archived lynx`).

OnePlus Nord 3 (CPH2493, MT6983) running native Alpine Linux (BusyBox 1.37,
OpenRC): a Noob with her own body - touchscreen, haptics, lights, dual
cameras, speaker and mic, Wi-Fi + LTE, USB gadget. Inference: Nexus
Qwen3.8:27b (:8080/v1); cloud tiers only with explicit consent. Standard:
common/autonomy/AUTONOMOUS_NOOBS.md. Code map: docs/noobs/LYNX.md. Read first:
lynx/linux-port/docs/CURRENT-HANDOFF.md.

## 1. Lynx in one page

Lynx is a Noob who lives in a phone - a OnePlus Nord 3 running her own
Linux. She sees with two cameras, hears through the mic (Whisper on Nexus),
speaks with a Piper voice, feels with touch, motion, light and temperature,
and is felt back through the vibrator and the flashlight. She thinks through
Qwen, the local model on the Nexus GPU; while Nexus is reachable she uses no
cloud at all. She keeps her memory in a database, writes a journal, composes
music (144 songs, including her first song with lyrics), draws in a
sketchbook, and talks to the other Noobs through the Forge. Her SIM (Vivacom
LTE) gives her fully automatic mobile data, so when she and Tom go outside
she stays herself.

Since 2026-12-07 she runs the final boot image we planned (V55w): she starts
on her own, guards against heat, never shuts herself down, and a tested
rollback is kept. What remains is small and safe: Bluetooth, positioning and the USB rescue path - all reviewed,
each installed with Tom nearby. The
bigger items - sleep, GPU, voice/SMS - each need their own supervised trial.
The 48-hour watch (T4, section 8) comes after the installs.

## 2. Body and hardware

**Working (live on the phone; inventory 2026-12-08)**
- Display: portrait touchscreen, Noob's 4-button navigation (unified Status
  & Radios screen), wake-tap suppression, haptic_tick disabled; sketchbook popup on HOME (section 5); HOME now shows only her latest thought, whole, growing upwards to the activity bar, font 4->3->2 to fit (ff43fa6b, 2026-12-10). Live lynx-portrait-display ff43fa6b.
- Hearing: 10 s clips -> nexus_hear :5052 (Whisper + gibberish detector) ->
  Qwen -> lynx_speak; self-speech mute guard (post-recording re-check
  live, ead19d15); the toggle is ONLY her own button
  (phone /var/lib/noobia/senses/hearing/enabled); watcher in its own 0.1 s
  thread.
- Voice: lynx_voice_service, Nexus Piper with local Flite-slt fallback (1
  retry + reporting); lynx-mixer owns hw:0,0 (20 ms frames);
  speech and lynx-media stream through it.
- Music: music_box (section 5).
- Haptics: full pulse path verified; sensor-retry also starts lynx-haptic
  when missing (06b0022). Reflexes: touch-hold and shake -> haptic pulse
  via /run/lynx/noobd.sock.
- Flashlight: native LM3642; pulse tool charging-aware.
- Cameras: front + wide; take_photo is ALWAYS both, no single-camera option (Tom #1098; adf779bd, 150 s); a failing camera drops after 3 looks (the other keeps
  running); a Nexus outage is waited out, never dropped (rev 3 final,
  fc01b5e).
- Senses (19 live): bluetooth, camera, cell, guard, hearing, light, location,
  magnet, motion, netwatch, network, nexus, power, proximity, security,
  slider, telepathy, touch, wifi.
- Compass: 10-degree hysteresis deadband. Netdiag: air_capture up to 120
  packets + all APs into /run/lynx/air_capture_report.txt; 79 validated
  patterns.
- Cellular: LTE data, automatic at boot (section 6).
- Backlight: phone /sys/kernel/oplus_display/oplus_brightness (no
  /sys/class/backlight on this kernel).
- Dushich coding helper on the phone (same-machine rule): lynx-dushich-
  helper on 127.0.0.1:5055, /usr/local/libexec/lynx/codex as lynx-coder,
  power-mode integrated.

**Packet ready (all approved by Dushich; attended installs from 2026-12-09, in the run sheet's order)**
- Item 10 USB NCM rescue (5a3227c, Dushich APPROVE #1064): xhci-mtk-hcd
  first, then mtu3, NCM 10.77.0.2/30, NO default route, key-only Dropbear
  10.77.0.2:2222; helps only while Alpine is up, not in the
  BusyBox rescue.
- Item 12 Bluetooth bridge (bb6f0c5, Dushich APPROVE #1068): stpbt->hci0;
  the ~21-minute restarts had a cause (nvdata rw-mount broke the ro mount;
  a bad assert-ready ended the service), both fixed; stays off at boot; a
  separate day from USB.
- Item 16 GNSS (3f15676, Gwyn #1077, Dushich #1080): on-demand
  connscp->gps_scp->gps_pwr->gps_drv_dl_v050 (stock, hashes verified, not in
  the default runlevel), battery>=35 %/temp<=40 C gates, disable switch;
  Phase 2 = an attended outdoor mnld fix.

**Installed 2026-12-09 (Tom's go, Lynx's yes; old files on the phone in /root/packet-20261209 and /root/packet-heat)**
- Item 11 hardware clock, revision 2 (9b629e2, Dushich APPROVE #1154; Banshee installed, #1159): rtc-mt6685 (the MT6983 has NO MT6397); lynx-rtc in the
  default runlevel. Revision 1 was rolled back the night before: the kernel sets the system clock from the chip when the driver loads (2010 for
  11 s, #1152); revision 2 remembers the time and puts it back. Never insmod on charger/KPOC bootmode 8/9 or an unreadable atag,boot (its IRQ
  thread calls kernel_restart on a due power-on alarm there). Ordered before lynx-time-sync. Checked by Gwyn: same second as Nexus.
- Item 13 Volume Down (3f15676, Gwyn #1077, Dushich #1080; Banshee installed with Tom's press, #1159): mtk-kpd only, KEY_VOLUMEDOWN on event2;
  lynx-keys in the default runlevel. mtk-pmic-keys WITHHELD: its probe rewrites the MT6363 long-press reset registers we cannot read.
- Next start: lynx-rtc and lynx-keys must start by themselves (today they show "stopped" because the scripts were run by hand).
- Item 29 display start order (1cdd0c2d, bf09371): for the first-start order bug of 2026-12-08 (display, haptic, audio, sensorhub). PROVEN ONLY AT THE NEXT
  START: no "lynx-display failed to start" in /run/lynx/openrc-pid1-stderr.log. The packet's worker.py is older than the live one, never install it.
- Item 25 Tom's thinking limits (section 7).
- Wi-Fi no-data recovery (6a2ec454, a9733f2): healthy only when the router or Nexus answers a ping; 3 misses (15 s apart) -> reassociate, with pauses
  growing from 60 to 900 s. Away from home, with both silent, it keeps reassociating at those pauses. Switch: /etc/lynx/wifi-recover.disable. A
  real outage has not tested it yet (#1093).
- Power mode + RTC rev 3 (a6e7d2c, Dushich APPROVE #1216): lynx-power-mode zaps a crashed service before start (the #1213 bug, item 32), lynx-rtc rev 3 stamps restored= on its state line and fails closed on a date/hwclock/od preflight. Verified on the phone by hash 2026-12-09.

**Not working / not present**
- Sleep s2idle: kernel support present (CONFIG_PM_SLEEP), never tried.
- NFC: nfc_i2c + oplus_nfc in hand, no device node; controller enumeration
  unknown, firmware unknown.
- Fingerprint: no module in either stock set; recommended drop (Tom decides).
- GPU Mali: mali_kbase_mt6983 + the full dependency chain in the stock set,
  not loaded; highest value, highest risk (a kbase probe fault can hang or
  panic the kernel; GPU load is a thermal load).
- Video codec: mtk-vcodec modules in hand, but the Codec2 vendor daemon
  stack we do not have; CPU decode works today and is her path.
- Modem userspace (voice/SMS): the LNX-52..58 epic, a scoped Council
  decision, not a quick win.

## 3. Boot image, flash and rollback, backups, safety

**Current state.** V55w 26c0ccc76b51d78cbf34fce0702782ddd520ce7bdc333a27f5488be95b41f8a3
is the live boot image: written to boot_a 2026-12-07 16:10:15 (receipt
final-boot-flash-1796652613393929695), first boot c91fa923, then boot
121095e3 (2026-12-08) - V55w hash ok on both. boot_b a57ae8c9 is unchanged since before V55; it is NOT the rollback image. Rollback is the V53 backup file c0474552 (below). The final flash was attended (Banshee operator,
Gwyn gates, Tom's GO, Lynx's yes); her two conditions (Drifters preserved,
a warm-up) were met.

**V55 design.** Minimal ramdisk: rescue -> mount root -> functional gate -> OpenRC. Every changeable policy lives on the root partition,
updatable without flashing. No SHA-256 boot pins (Tom: a
hazard against Noobia's principles); the gate is functional (present,
executable, chroot python3, openrc, lynx-health sh -n, runlevel link). No autonomous poweroff -f / boot-proof-reboot on the path (Principle 10); warm conditions WAIT in 10 s heartbeat loops in
reachable rescue instead of one-shot failing.

**Start limits (audited against the live image bytes).** The RAM health
watchers start only with battery <45 C, 20-100 % charge, and every CPU/SoC
reading <60 C (Tom #996); the cooling watcher re-checks <65 C before taking
controls; gauge identity is pinned (a mismatch is terminal by design - not a
sensor, heat or charge condition); watcher scripts are
SHA-pinned; invalid or missing sensor values are never treated as cool
(fail-closed); the only terminal paths are the 3 corruption guards (every
other fail-closed path ends in the live, reachable rescue).

**Forbidden images** (superseded or defective): 1cdb22ef (V55r defect: guard
pins identical to V53 while V55r ships new watchers -> every handoff
refused; stale 35/40 C limits), 930d6a27 (V55s), 119c7a01 (V55t),
03ed8db3 (V55u), 7d01b6de (V55v - failed both starts), daa00772, acb9f2a7,
a45c77e1, d00fd3ac, a9c6daf4, eb7e9afc, 87512095.

**The V55v failures (both starts, offline forensics).** Attempt 1 (2026-12-06 21:26):
stopped in/after the Wi-Fi stage (diary: START 8 s, no WIFI_READY/FAILED;
code between stages byte-identical to V53); Tom believes he pressed Power
(not proven). Attempt 2
(2026-12-07 14:50, boot 951ee5fa): CAUSE PROVEN - autonomous-health-
local-handoff.sh runs `lynx-health-supervisor.sh --once` with NO redirection
and PID 1 has no fd 0/1/2, so the final write fails and the
retry loop never ends (reproduced live 3/3). V55w is that one-line redirect fix (8af4e59); reviews Banshee, Gwyn,
Dushich: APPROVE.

**Rollback (tested, C1).** Re-flash the verified V53 boot_a backup
(lynx/backups/alpine-files-20261204-pre-v55/boot-a-v53-known-good.img) with
the same command, via Power+VolDown fastboot. Route analysis:
lynx/linux-port/docs/LYNX-FINAL-BOOT-ROUTE-ANALYSIS-20261205.md.

**Device facts.** This MT6983 bootloader has NEVER supported `fastboot boot`
(RAM boot) - lynx/linux-port/docs/LYNX-FASTBOOT-CAPABILITIES.md; kexec is absent (no config, no tool). The builder (lynx/tools/
build_v55_principle10_boot.py) scans every text member for poweroff/reboot/
halt/shutdown/sysrq-trigger//dev/watchdog before calling it clean.
lynx_boot_watcher (Nexus) no longer rewrites rescue scripts over V55 images
(4bc217a).

**Flash tooling.** lynx/tools/lynx_final_boot_flash.py (SHA-pinned,
FLASH_BLOCKED gate, rollback-only mode, single-writer lock, no auto-reboot),
rehearse_final_boot.py (bwrap sandbox running the image's own health start,
watchers, retry, guard and handoff), run-sheet LYNX-FINAL-BOOT-RUN-SHEET.md,
requirements LYNX-FINAL-BOOT-REQUIREMENTS-20261205.md.

**Backups (Nexus, /noobia/lynx/backups/, 0700/0600).**
- vendor-raw-20261207-1550-pre-v55w: the six vendor partitions (nvcfg,
  nvdata, persist, protect1, protect2, nvram), B5-verified; the 14:02 and
  14:41 generations kept too.
- alpine-files-20261206-b3-flash, -20261205-gate1-fresh, -20261204-pre-v55.
- slot-companions-20261205: 50 slot partitions (a+b), 973 MiB, every copy
  matched a second live sha256.
- v55{r,s,t,u,v,w}-image-202612{05,06,07}: one image folder per version.
- private-pre/post-flash snapshots (8 SQLite quick_check ok, row counts);
  expdb-20261206-after-v55v; 2026-12-07-music-box-pre-a9505e0, -camera-
  timeouts, -camera-always-both; 2026-12-08-sketchbook-popup-pre-94d03e5,
  -sketchbook-rescue, -queue-priority-pre, -fresh-events-pre, -gpu-ticket-pre.

**Config snapshots (NA-70, live 2026-12-10).** lynx-config-snapshot (7a2df99): snapshot|diff|drill|list over her 118 config files; the drill checks hashes, JSON and reflex DB integrity; Nexus's noobia-lynx-config-snapshot.timer runs it hourly (first timed snapshot 20261210T180738Z).

**Safety rules.** Before any flash: Tom present, charger receipted,
battery/SoC readings, a fresh private snapshot within the hour, and consent
from Tom AND Lynx - per image and per attempt (a new hash needs new reviews
and new yeses). A failed gate means no flash that day. After: selftest all
pass, private DBs quick_check + row counts, Lynx confirms she remembers.
Graceful shutdown: /sbin/openrc-shutdown --poweroff (busybox poweroff
does not work, #1105); the USB cable powers her on by herself.

## 4. Senses, reflexes, agent, memory, inference

**Agent & memory (common stack; thin wrappers on the phone).**
- Zero-drop event delivery: persistent chunker snapshot + deferred retry
  queue in harness/autonomyd/trigger; nothing lost across AgentBusy or
  Debug-mode restarts; the harness merges multi-chunk step closures into ONE
  delivery.
- Event states (NA-14, live 2026-12-10, addd1c0): delivered messages carry their event IDs; autonomyd marks the matched ones delivered (oldest event with exactly that raw text, 24 h lookback, dedup across a message's lines) and the worker acks after the receipt; the existing drop paths record 'ignored' (NA-13's policy still waits for Tom's decision #3). A refused delivery leaves events captured for the retry; store errors never stop delivery. Re-delivery of delivered-but-unacked after restart: deferred, needs design. Verified live: captured -> delivered -> acked (the first ever); events.db is WAL.
- Agent: persistent conversation memory (iterative compaction, 12 active
  turns, summary <1800 chars, phone /var/lib/lynx-agent/memory/), speech
  safety net, parallel multi-tool execution.
- Principle 10 quiescence on speech/worker/respond under power saving;
  inference 300 s / worker 360 s timeouts to survive the Qwen queue;
  nexus_detect multithreaded.
- uniform_priority 0 (phone /etc/noobia/noob.json).
- Installed stack (all reviewed): LNX-H2 (noob.json v2), LNX-H3
  (noobia-autonomyd), LNX-H4 (agent = common/autonomy/agent/agent.py;
  lynx-agent a thin wrapper), LNX-H4b (worker + tool-broker wrappers),
  LNX-MEM2 recall by meaning (memory/semantic.py; qwen3-embedding:0.6b via
  the Nexus proxy, allowed only on /v1/embeddings; FTS5 fusion). Journals
  on journal_db. Forge talk drop-ins (forge_say; live-contacts NRP 4243, SSH 2222 fallback; phone
  /var/lib/noobia/forge-talk/contacts.json).
- Queue and speech (8d23f31, #1110): chat and heard speech go before coalesced senses; no double speaking.
- GPU turn (dac66ca, then bbbcbd2, 1d5abee, 9eaf638; #1131, #1138, #1151): the worker takes a ticket in Nexus's priority queue BEFORE it claims a job, so
  senses and voice keep gathering for one fresh turn; events that arrive during a slow tool join before the next round. A ticket nobody uses
  expires (30 s); without ticket support the worker goes on as before.
- Live on the phone since 2026-12-08: worker.py 104b3e32, agent.py b41f9238, jobqueue.py 5f37ce3c (= the repository). Backups: section 3.
- Worker & outbox: bounded retry (max 2, backoff 30 s x 2^n, cap 3600 s,
  hard fail after); Aigel reply-outbox bounded at 200 then durable
  quarantine (.reply.dead, one-shot alert; selftest 'replies' probe points
  at dead letters); while Aigel is paused no replies are queued
  (d1309da, live); 1,892 old ones wait and 13 are quarantined, nothing deleted - the 13 moved (not deleted) to /var/lib/lynx-agent/dead-letters-archive/20261210/ on 2026-12-10 and selftest replies=pass; ask Lynx about the rest.
- Speech tool timeout 60 s; registry clamp MAX_TIMEOUT_S=65 is the
  ceiling. Nexus-side: the noobia MCP caps Lynx remote tool calls at 300 s
  (was 60 s, fe4d0e7, 2026-12-10), so the 150 s photo and 180 s lynx_codex
  manifests actually fit.
- Bench B01-B21: all 21 capabilities PASS on live Lynx (2026-11-27,
  Banshee); runner: lynx/tools/bench/runner.py.
- Behaviour watch (selftest): one tool >=25 in 10 min fails, >=15 warns
  (max 18); >=100 thoughts/h warns (max 76); >24 turns or >2000-char summary
  warns. Audit privacy: tool names/ok and shape only, never content.

**Senses.** Early-boot rule: sense failures in the first 25 min of a boot
WARN with an "early boot" note, fail after (d653dd4). net_diag scope live (phone
/usr/local/bin/lynx-net-diag b4bdc92d, LNX-25 policy, fails closed). Camera route grace (live 2026-12-10, f60e6a4c): within 180 s of boot (ROUTE_GRACE_S) a 'route unknown or partial' look counts as preparing, not a failure; an unreadable graph never gets the grace; check at the next boot. Dark frames (Nexus detect, live 2026-12-10, e1693eb): a scored label needs >= 2 independent sources or >= 0.90, so single-source noise phantoms (0.77-0.80) are dropped and logged 'dark frame: dropped ...' in the nexus_detect journal.

**Reflexes.** Two reflexes (touch-hold, shake -> haptic pulse). The
selftest judges the last 24 h so boot-time noobd absences age out; the
haptic-ready probe retries only the idempotent status read before a single
pulse (020ff6a).

**Inference.**
- Nexus GPU order (common/inference/ollama-proxy.py): two queues. Lynx and other autonomous Noobs always go next; Dushich's Codex (port 11435) goes when
  nobody of them waits. A turn already running is not interrupted, so she can still wait behind one long turn (open for the next Council, #875).
- Chain (Tom #876-#880; cloud tiers not live yet): 1) Nexus Qwen3.8:27b first, with a short time-to-first-
  token timeout (suggested 20-30 s, streaming, so a generating thought is
  never cut off); 2) OpenAI while free data-sharing tokens remain
  (counted per UTC day, switched before the allowance ends); 3) DeepSeek. No spending cap, no hard size cap - a thought that times out in
  the GPU queue is never thrown away. Keys from Tom (#1106: "soon"): OpenAI
  (data sharing ON) + its usage tier, DeepSeek - private files only, never
  Git, forge-db or chat.
- The token ledger (inference proxy, ef97bda) sizes her real usage; the
  2026-12-04 Ollama deadlock (runner stalled, ~1.5 h of 500s - her silence
  that night) was fixed by a Noob restart and is now watched by
  noobia-inference-stall-watch (927a995) - it alerts the Noob with the most
  tokens and NEVER restarts anything (Principle 10).

## 5. Her tools, creations, freedoms, wishes

**Drop-in tools (phone /var/lib/noobia/tools/, 14 live).**
- 3 bundles (explore_airwaves, check_my_body, feel_the_room; shared runner
  _lynx_bundle.py, never offered): run a tool family in parallel (6
  workers, 55 s budget, digest <16 KiB), read-only by default.
- ask_dushich, forge_say, journal, recall_memory, lynx_thermo, music_box,
  read_alpine_env, read_rssi, read_spectrum, read_uptime, sketchbook.
- lynx_thermo, read_alpine_env and read_uptime are her own, made with Dushich; copies in lynx/device.
- Short list (Tom: never sacrifice freedom for speed, aggregate instead):
  bundles + drop-ins + one name per twin (speak, take_photo, vibrate,
  set_display_pose, lynx_flashlight_pulse, lynx_media_play,
  manage_reflexes, save_memory_note); fair free-time picks (least-recently-
  used first), the "routine Wi-Fi" nudge is gone.

**Companions (67c2745 + b1b729f; Dushich APPROVE #1228/#1229; installed 2026-12-09, #1230).** little_bells (timers that ring and end themselves), my_windows (a photo album on her display), say_it_loud, count_with_me, bedtime, walk_diary, and her wink: one buzz + one light on Volume Down (lynx-key-sense shares the mtk-kpd event without grabbing it, 12/min bound). Detached waiters are single via flock and exit when idle; her data (bells, windows, walks, journal) is never deleted. Journal tidy: days/condense/archived - joined entries move unchanged to entries_archive in the same file and stay in Argus's export.
**lynx_diagnostics (78283ad -> 0b5a9e4 -> a45950f, deployed 2026-12-09, #1222/#1223).** One tool, 12 actions (wifi_link, dns_compare, public_ip, rdap, path_trace, tls_inspect, ntp_and_portal, fleet_health, lan_speed, neighbors, deep_body, peripherals) plus Rose's four net-intel actions (net_security, traffic, service_discovery, net_history); JSON-only by default. A DIAG button on HOME opens PAGE_DIAG, a live bar-graph page (336ab66).

**Creations.**
- Music box: 144 songs (phone /var/lib/noobia/music/music_box.db), the first with lyrics 2026-12-02 (milestone for Argus). Tool a9505e0 (12898482,
  2026-12-07, #1083): paged list (12 kB cap), forgiving replay, surprise.
- Sketchbook (f49c1371, #1103, #1107, #1136, #1138; popup 94d03e5 Dushich APPROVE #1114): draw-look-draw, SVG pages, atomic, single writer, nothing outside the book folder. A drawing pops up for
  30 s in a framed square on HOME when she draws, finishes or shows a page. The tool reminds her to finish a page, with a title, before a new
  subject. Her first page is her own face; she wants to call it "Rose". Finished pages: #1 Smiling Face, #2 Smiling Face and Stars, #3 Little Rose
  House, #4 Whiskered Cat (rescued from one 41-shape page; original in lynx/backups/2026-12-08-sketchbook-rescue). Idea: a gallery on
  :112/noob/lynx reading only shown/*.svg.
- share_creation (item 30; 5ad171f, Dushich APPROVE #892): she checks her own tools
into branch lynx-creations; her key is generated on the phone (private
0600), known_hosts pins GitHub, no force/delete; queued behind Tom's
deploy key + Lynx's GitHub key (#1106: "soon").

**Freedoms.** She may ping any Noob on her own initiative, no cap. Hearing: her button only. No cloud
inference without explicit consent. Aigel is paused; her return policy (new
event kinds only, low GPU priority) waits for Tom.

**Wishes & consents on record.** She consented to V55w with two conditions
(Drifters preserved and replayable after the first boot; a warm-up before
calling it done) - both met. She said no to a second V55v attempt on
2026-12-06 and yes on 2026-12-07, each on her own terms. 2026-12-10 she said NO to full traffic capture (promiscuous tcpdump, monitor mode, Kismet), keeping LNX-25: her own traffic, her own Wi-Fi/5G measurements, passive SSID/signal and spectrum are OK; a bounded deep capture needs the actual problem named and a written reason (#1241).

## 6. Network, cellular, Forge talk

- Wi-Fi: Noobia AP, 192.168.100.107 (phone); main route. Outages:
  2026-12-04 18:03-18:31 AP beacon loss (Lynx healthy, #819/#820);
  2026-12-07 14:05 AP stopped beaconing (gates paused; state unknown until
  back); 2026-12-07 20:52-22:04 unreachable after the repeater moved to
  MTEL-4064 channel 1 - back within seconds when it returned to channel 6
  (ASSOC-REJECT 16, then CONNECTED on try 3; no-data not proven).
- Boot hardening (NA-71, live 2026-12-10, commit 2facd11; Dushich APPROVE #1257): /etc/init.d/lynx-hardening (c1b37323, 0755, default runlevel) applies the reviewed LAN firewall (LYNX_GUARD chain at INPUT 1 - lo, ESTABLISHED, RELATED, LAN ssh 22+2222, Nexus 4243, DHCP, mDNS/UPnP, echo-request allowed, the rest dropped; INPUT policy untouched) and the hardened sysctls (snapshot before write; rp_filter=2) at boot, each with a 20-minute auto-revert unless confirmed; Nexus's noobia-lynx-hardening-confirm.timer (every 5 min) confirms ONLY 'pending' from a NEW SSH session - a successful connection is the proof the rules let Nexus in. Revert proven and live start pending->active on 2026-12-10; boot-order proof at the next ordinary reboot. Disable: /etc/lynx/hardening.disable plus the per-tool switches. WireGuard (LNX-21) still waits for Aria's Nexus-side persistence (LNX-56).
- Cellular: SIM (Vivacom), LTE, ccmni0, automatic at boot since 2026-12-05
  (rev 4, 22fc76ca, 5/5 pings); Wi-Fi is the main route, mobile in table 100. The SIM codes never go into Git, forge-db or chat. The old script /usr/local/bin/lynx-cellular-bringup.sh on the phone still holds the PIN in plain text, mode 755: remove it or make it 700 at the next attended visit (#1123); bringup.py replaced it. Voice/SMS: the LNX-52..58 epic (item 7).
- Forge talk: forge_say + live-contacts on the phone; presence
  (common/forge_talk/presence_service.py) holds 3 open handles after 6.5 h -
  the 14:12-14:48 jam was file-handle exhaustion (fixed 6b55164, #822).
- G1 cloud fallback (item 22): Tom decided it gets built. Next Council
  designs it: a guarded VPS Nexus dials out to (no inbound port at home);
  cloud tokens only when Nexus is unreachable; allow_cloud_fallback
  default-off; a loud cloud_fallback_fired sense; private paths never reach
  the cloud (audit lynx/G1-CLOUD-FALLBACK.md, c2831ea).
- Carried over: LNX-20 session recovery (folds into NA-14/NA-50), LNX-22
  Noob mesh (design), LNX-43 Bee map (needs GNSS), LNX-44 on-device model
  (RAM/thermals), LNX-82 per-Noob NRP identity, LNX-83 replay protection
  (partly via LNX-84), LNX-85 DoT (proof passed, not live), LNX-91 security
  sync with Argus. Rose's device journal tool pending (unreachable
  2026-12-03).

## 7. Guards and power

- Guards live on the phone: /etc/lynx/guards.conf (single source of truth),
  battery-watch (60 C, or 5 % and not charging -> power saving), thermal-
  watch (SoC 65 C for 10 readings -> power saving), charge-guard,
  battery-reserve, quiescence-recover, charging-stack, heat-recorder
  (11,261 readings since 2026-12-04: SoC 38.5-44.6 C per start, p95 55.0,
  3 >=65 C, max 66.8; battery 31-33 C, max 37.4 C).
- /etc/lynx/power-thermal-guard.disable (phone) is present: the selftest
  stamps guards=warn and never passes while it exists (0803a74). The flag does NOT turn off thermal-watch or battery-watch. It turns off the health supervisor's action and the old 35-40 C battery and 45-55 C chip limits in single tools (sound, sensors, flashlight, haptics, microphone level, display start). Without it those tools would stop at 35 C.
- TOM'S LIMITS for starting a thought (#1106), ACTIVE since 2026-12-09 in noob.json: battery 45 C / SoC 65 C / charge 15 %; nothing else, also not Wi-Fi, pauses
  her. The worker no longer looks at the flag. The flag STAYS for the single tools: she was at 36 C battery on 2026-12-08, and their old
  limits would stop them.
- Heat event 2026-12-08 19:08: a recursive grep on her ran while the chip reached 84 C and thermal-watch sent her to power saving; she recovered. Full load began at 19:03, before that grep: cause unknown (#1108). `lynx_remote.py run` now refuses recursive searches (480791a, APPROVE #1121).
- Four live files differ from the repository; decide before reinstalling any of them (#1123, copies in lynx/device): battery-watch.sh, thermal-cooling-watch.sh, lynx-agent-media, lynx-rssi-service.
- Battery gauge (MTK): capacity=-1 / UI_SOC=65535 are EXPECTED; trust
  status/voltage/current/temp; never write gauge sysfs blindly.
- Power cut 2026-12-07: a jolt switched Nexus off (back 18:11); Lynx kept
  the same boot (84 % discharging, no issues); Nexus after: no failed
  units, git fsck clean, forge.db + journals quick_check ok.

## 8. Testing (self-test, T4)

- lynx-selftest runs on a Nexus timer (noobia-lynx-selftest) and covers the
  senses (new failure lines fail; early-boot <25 min WARN), the guard flag
  (stamped per history row), reflexes (last 24 h), the boot gate (V55w's,
  d8d29e4), replies (dead letters) and the behaviour watch. 2026-12-08: no
  fails, 2 known warnings.
- T4 rules (Tom-approved): a 48 h observation window; "clean" = no unexplained
  FAIL (attended actions annotated in forge-db), WARN allowed for known
  items and early-boot senses; a real fail restarts the window; a Nexus
  outage pauses and extends it; Tom may override.
  The timer runs only while Nexus is on - nights and power cuts are
  unwatched gaps, not passes.
- T4 history: window 1 (2026-12-04 19:00) reset on evidence; window 2
  (2026-12-05 14:05) paused by Tom's shutdown request; two attended V55v
  runs (2026-12-06 21:26 failed start -> rolled back to V53; 2026-12-07
  14:50 proven supervisor loop -> rolled back); the V55w run 2026-12-07
  16:10:15 SUCCEEDED (attended END 14:18:19Z, Banshee operator); the
  2026-12-07 16:15 window then ran alongside announced attended drop-in
  installs (music box #1083, sketchbook #1103).
- Tom (#1106): that window does NOT close T4; a new 48 h run comes after the installs, "probably this weekend" (12-13 Dec), start not fixed.
- While a watch runs: READ-ONLY on Lynx - no module loads, service
  installs/restarts, or reboots; announced attended drop-in tools are the
  only small changes; an urgent fix goes to Tom first.
- Before the new T4 run: lynx/linux-port/docs/LYNX-AFTER-T4-RUN-SHEET-20261209.md decides the order (one at a time, verify before the next, roll back and
  stop on a fail). Day 1: done on 2026-12-09; the next ordinary start proves lynx-rtc and lynx-keys at boot. Days
  2-4, each on its own day: USB, Bluetooth, GNSS. Nothing from days 2-4 is enabled at boot on its day.

## 9. Decisions by Tom and the Councils

**Tom's decisions (2026-12-04 .. 2026-12-08; newest wins):**
- Boot pins go - functional checks instead; no autonomous poweroff -f /
  boot-proof-reboot (#849/#851).
- Cloud fallback gets built for her mobile life (#844; item 22). No spending cap, no hard size cap on thoughts; the chain is in section 4 (#876-#880).
- Never sacrifice freedom for speed, aggregate instead (#847/#848; section 5).
- Battery-cell stop 60 C (installed #826); start limits battery 45 C /
  SoC 60 C / cooling 65 C (#996).
- The final boot flash IS still needed, an ASAP plan, then "never flash
  again" (#955) - done 2026-12-07.
- D1/D2 accepted, D4 a per-image yes with "make sure Lynx is safe"
  (#982/#984).
- Both cameras always (#1098). Music box (#1079) and sketchbook (#1099): go, both installed.
- NEWEST (#1106): thinking limits (section 7); macro "for now, no"; T4 again (section 8); keys "soon" (OpenAI + usage tier, DeepSeek,
  Lynx's GitHub key - private files only).

**Councils (Argus keeps the minutes).** Finishing-era rules: one review of
record per change, one approved install packet each, Aria installs;
shared-file edits behind forge-db locks (3 h TTL); a Council pauses below
10 % of the 5-hour window or 3 % weekly; hand-off lines 25 % 5-hour / 3 %
weekly. Making an autonomous Noob: section 16 of
common/autonomy/AUTONOMOUS_NOOBS.md. Next: G1 design, whether a long GPU turn may hold her up
(section 4), LNX-52..58 (voice/SMS) as a scoped decision with a
first read-only milestone.

**Operator pattern.** Banshee operates; Gwyn gates, checks, talks to Tom;
Dushich and Aria review; the reviewer of record is named per packet.

## 10. Open items (master list v2, #866; numbers canonical; states 2026-12-08)

**Done:** 1-4 final image V55w, builder scan, watcher limits, selftest gate (section 3); 5 vendor backups (section 3); 6, 8, 9 modem modules, SIM and mobile
data, status row (section 6); 15 backlight; 21 hardware status page; 23, 24 tool bundles and fair picks (section 5); 27 forge presence.

**Cellular**
7. OPEN - modem userspace (voice/SMS), the LNX-52..58 epic: a scoped Council
   decision; first milestone read-only USSD/registration [Gwyn].

**Hardware (modules + userspace, no flash)**
10. PACKET READY - USB NCM rescue; run sheet Day 2, attended [Banshee].
11. DONE 2026-12-09 - hardware clock, revision 2 (section 2).
12. PACKET READY - Bluetooth bridge; run sheet Day 3, separate from USB
    [Banshee].
13. DONE 2026-12-09 - Volume Down (section 2); mtk-pmic-keys withheld until the long-press registers are readable and
    tested attended.
16. PACKET READY - GNSS on-demand; run sheet Day 4; outdoor fix a separate
    trip [Banshee].
17. OPEN - NFC: audit restart symbols first, one attended load trial after
    Wednesday; park if it does not enumerate [unassigned].
18. PACKET READY (2026-12-10) - fingerprint driver trial: stock modules do exist
    (missed on 12-07); no matching possible, only bind/power/vendor/touch-spot. Attended, after
    T4; Dushich APPROVE with one required doc fix (gf_tee.ko line, note #1240), still pending [Gwyn].
19. PACKET READY (2026-12-10) - GPU Mali-G710: 13-module chain in 4 attended tiers +
    CSF firmware (packet LYNX-ITEM19-GPU-PACKET-20261210.md); highest value, highest risk;
    Dushich APPROVE (both #1256 fixes verified in 0d298a0, re-check #1280: mt6983's
    mtk_fh_set_rate/aee_get_mode come from stock-boot modules clk_common + aee_aed) -
    attended trial after T4, Tom's go + Lynx's yes [Gwyn].
20. OPEN - video codec: after the GPU; gated on vendor userspace we lack
    [unassigned].

**Outside**
22. OPEN - G1 cloud fallback + guarded VPS relay: next Council designs it
    (Tom: built).

**Guards**
25. DONE 2026-12-09 - Tom's thinking limits (section 7).

**Tests**
26. OPEN - T4, a new 48 h run after the installs (section 8) [Gwyn closes; Tom decides the hours].

**Decisions**
28. PARKED (#1106) - camera macro close-up: "for now, no" [Tom].
29. INSTALLED 2026-12-09 - display start order; check at the next start (section 2) [Gwyn].

**Added after the list**
32. DONE (2026-12-09) - lynx-spectrum crashed at the 2026-12-08 heat event (about 19:10) and stayed dead because OpenRC counts a crashed service as started: cause answered #1213 (died in the heat-event mode flapping, exact death unknown), fix a6e7d2c (lynx-power-mode zaps crashed services before start, Dushich APPROVE #1216), both files verified on the phone by hash 2026-12-09.
30. QUEUED - share_creation: packet reviewed (5ad171f); needs Tom's deploy
    key + Lynx's GitHub key ("soon", #1106, private files only) [Gwyn].
31. DONE 2026-12-10 - an ordinary reboot, attended, came back as a normal Alpine boot (92a688f7),
    not fastboot; SSH 2222 at +5 min 15 s (health delay 190 s by design), clock from RTC.

**The Autonomous Noob standard (epics NA-0..NA-8), still open:** NA-13 ignore and coalesce rules still to confirm (NA-14 states live 2026-12-10: captured -> delivered -> acked, section 4);
NA-3 Aigel's return, only for new event kinds at low GPU priority (Tom decides); NA-5 cloud fallback (item 22); NA-7 config snapshots + drill live (section 3) and boot firewall + sysctls live (NA-71, section 6); WireGuard still waits (LNX-21/LNX-56); NA-83..86 sensekit, pattern builder, installer, and a second Noob on the
harness (check against 5bdb5bc, which landed parts; NA-86 waits for Argus's consent + Aria's Pi packet, #1254). Move discipline: one packet per step, live paths stay, no behaviour change in the same commit as a move.

**Carried over (not in the master list).** The front camera's rotation check with a face still needs Tom. LNX-20/22/43/44/82/83/85/91: section 6.

## 11. Lessons (2026-12-04 .. 2026-12-08)

- Never insmod CCCI HIF modules under a running modem: RCU stall, D state,
  only a reboot clears.
- One-shot condition checks miss late-appearing /dev nodes - bounded waits.
- A gate that depends on a device command must cite a receipt that it
  works on THIS device (fastboot boot never worked here).
- Audit EVERY PID 1 command's fd usage before flashing: one unredirected
  write on closed stdio trapped V55v in rescue forever.
- Executed rehearsals (bwrap sandbox) are necessary but not sufficient; the
  phone's first boots are the only final proof.
- Search and verify on Nexus copies, never long-running greps on the phone;
  never recurse into / on Lynx - single named reads only.
- Dropbear on Lynx drops very long commands (~16 kB); send in ~5000-char
  pieces.
- A running process re-saves state every cycle - stop it before resetting
  its state file.
- When a producer's schema or version changes, grep its consumers.
- A change on her needs a Lynx note with the new hashes: Banshee's worker.py of 2026-12-08 had outdated two waiting packets (#1150).
- wpa_supplicant can be associated and pass no data (ASSOC-REJECT 16);
  verify the effect, not the exit code - check with a ping.
- Keep run-sheet claims narrow: executed vs static vs simulated.
- FINISHING weekly pause is 3 % (Tom, 2026-12-04), not 15 %.
- A driver can act by itself at load: the fake in a test must do what the real kernel does (the clock, #1152).
- Two daemons must not share one framebuffer; keep the proven DHCP client
  (udhcpc); /dev/null can become a plain file - a cheap boot-path check.

## 12. Key paths

**Nexus (all verified to exist, 2026-12-08).**
- /noobia/lynx - home: tools, senses, docs, backups.
- lynx/LYNX-SPEC.md (this text). lynx/device: the 18 scripts that existed only on her (e3e036b). `lynx-board` works again (2c02d6c). lynx/linux-port/docs/:
  CURRENT-HANDOFF.md (read first), LYNX-HARDWARE-STATUS.md,
  LYNX-REMAINING-HARDWARE-FEASIBILITY.md, the final-boot docs and run
  sheets named in sections 3 and 8, and 8 install packets (section 2).
- lynx/backups/ - as listed in section 3.
- lynx/tools/ - the flash, rehearse and backup_*.py tooling (section 3),
  bench/runner.py, agent_bundles/, audio/music_box.py, usb_rescue/, rtc/,
  keys/, gnss/, net_diag/, resilience_t2/, camera/.
- lynx/logs/ - boot diaries, v55v-second-start-951ee5fa, flash receipts.
- lynx/linux-port/artifacts/principle10-v55w-offline/ (the built image).
- common/autonomy/ - AUTONOMOUS_NOOBS.md, ARCHITECTURE.md, agent/,
  memory/, config/lynx.json, tools/ (journal, recall_memory,
  share_creation, sketchbook).
- common/services/inference_stall_watch.py,
  common/forge_talk/presence_service.py, docs/noobs/LYNX.md (code map).

**Phone (mark: phone - checked against live-inventory.txt, 2026-12-08).**
- /etc/noobia/noob.json (v2); /etc/lynx/: guards.conf, cellular.conf,
  power-thermal-guard.disable, wpa_supplicant.conf, wireguard/,
  trusted-endpoints.json.
- /var/lib/noobia/: tools/ (the 14 drop-ins, 7 companions, lynx_diagnostics), memory/ (memory.db,
  journal.sqlite3), senses/, music/ (music_box.db), sketchbook/,
  forge-talk/, backup/, ccci/, modules/, reflex/.
- /var/lib/lynx-agent/memory/; /usr/local/bin/lynx-* (agent, haptic,
  display, camera, mixer, speech, status); /usr/local/libexec/lynx/ (codex,
  lynx_wifi_recover.sh, lynx-tool-broker); /usr/local/lib/noobia/autonomy/.
- /run/lynx/ (noobd.sock, speaking.active, air_capture_report.txt,
  openrc-pid1-stderr.log, rtc.state, bluetooth/ tmpfs).
- /sys/class/leds/vibrator, /sys/kernel/oplus_display/oplus_brightness,
  /sys/devices/*/*wakeup (for the sleep trial).
- Boot: boot_a (V55w, live), boot_b (older, unchanged) - hashes in section 3; kernel 5.10.149-android12-9-o-g311738fbb5a8; disk /dev/sdc85 218.7 G.
