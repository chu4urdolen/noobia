# Where code lives: Lynx's files or common autonomy

*Rule by Tom, 2026-12-03, widened 2026-12-12 (rule 5). Audit and plan by Gwyn,
against `main`.*

## The rule

1. **A function only Lynx has lives in `lynx/`.** Her hardware readers (touch over
   NRP, the BMI260, the CAMSV camera, the alert slider), her display, her power
   modes and boot chain, her install packets, and her words (patterns,
   personality, tool names) all stay with her.
2. **Anything another Noob could use moves to `common/autonomy/`** when it is about
   autonomy, the agent, senses, memory or continuity. Other shared code goes to
   `common/`.
3. **What follows from this:**
   - Common code never imports from `lynx/`.
   - Common code never defaults to Lynx's values (her name, `/etc/lynx`,
     `/var/log/lynx`). Those come from her `noob.json` through `noob.py`.
   - When a shared service needs a Lynx-only function, the function stays in
     `lynx/` and the service loads it by name. This is a plug-in, not a copy.
4. **Moving code that runs on her phone** is a reviewed install packet, like any
   change on Lynx. Moving repo-only code (tests, builders, docs) needs no packet.
5. **Anything that works on Linux in general lives in `common/`** (Tom,
   2026-12-12), not only autonomy code: services, tools and senses that read
   `ip`, `iw`, `/proc`, `/sys/class/thermal`, logs, or the network. Lynx
   (Alpine, OpenRC, BusyBox) and Argus (Debian 13, systemd, Pi 5) are both Linux,
   so **Argus is where networked Linux services are prototyped**: a shared sense
   proven on his Pi then reaches Lynx by her own packet. Code that runs on both
   must work with BusyBox and GNU tools alike and ship an OpenRC script and a
   systemd unit from the same source. Section C lists her Linux-generic code.

## A. Generic code still in `lynx/`: moves to common

| # | Lynx file | Goes to | Why it is generic | When |
|---|---|---|---|---|
| A1 | `senses/common/lynx_senses_lib.py`, `lynx_sense_kit.py`, `lynx_senses_loop.py` | `common/autonomy/sensekit/` (already exists, unused) | sense line emit, state cache, baseline, hysteresis and the loop are the same for every Noob; only the readers are Lynx's | packet H6a: her 21 live senses switch to sensekit; `lynx_senses_lib` keeps only her hardware readers |
| A2 | `tools/agent/lynx_aigel_adapter.py` | `common/autonomy/agent/adapter.py` | "a message becomes a job in the common job queue" is every Noob's route; the 5 s touch debounce becomes a COALESCE rule in `noob.json` | packet H6b (autonomyd loads it by `adapter.spec`) |
| A3 | `tools/agent/lynx_injection.py` | already `common/autonomy/agent/injection.py` (a twin) | prompt-injection checks protect every Noob | H6b: the adapter and `security/run_security_regression.py` switch, then the Lynx copy goes |
| A4 | `tools/agent/lynx_agent_health.py`, `lynx_codex_tool.py` | already `agent/health.py`, `agent/coder_tool.py` (twins) | queue health and "ask my coder" are common tools | H6b: her two tool scripts point at the common ones, then the copies go |
| A5 | `tools/agent/lynx_reflex.py` | `common/autonomy/reflex/tool.py` | the reflex engine is common; its agent tool is too | packet H6c |
| A6 | `tools/stream_logger.py` | `common/autonomy/stream_logger.py`, log in `<home>/logs/stream.jsonl` | common `harness.py` and `agent/agent.py` already import it (by reaching into `lynx/tools`) | H6c, together with `lynx-stream-log` and Banshee's debug screen, which read the log path |
| A7 | builder helpers in `autonomy/make_patterns.py` | `common/autonomy/patterns_build.py` (exists) | every Noob builds patterns the same way; Lynx keeps only her pattern list | repo only, anytime: check `patterns-lynx.json` comes out byte-identical |
| A8 | the SSH copy helper in `tools/memory/install_h2.py` (`remote`, `cat > X.new && chmod && mv`) | `common/autonomy/sh/` or a small `common/autonomy/install.py` | every Noob's install packet needs exactly this | repo only, with the next packet |

## B. Lynx-only code in common: moves to Lynx or is neutralized

| # | Common file | What is Lynx's in it | Fix |
|---|---|---|---|
| B1 | `events.py`, `aigel_client.py`, `pattern_db.py`, `reflex/engine.py`, `reflex/noob_reflex.py`, `memory/journal.py` | default name/host `"lynx"`, author `"lynx-coder"` | required argument, or `Noob.load().name`. Today a second Noob that forgets the argument silently becomes "lynx" |
| B2 | `views.py`, `prioritizer.py` | default log `/var/log/lynx/messages`, default source `lynx-bluetoothd` | from `noob.json` `logs.view` and `autonomy.prioritizer.sources` (Lynx's file already has both) |
| B3 | `route.py`, `memory/boot.py`, `memory/lifestory.py` | `/etc/lynx/*.key`, `/etc/lynx/brain.json`, seed "I am Lynx…" | `noob.json` `keys` and `memory.seed`; `route.py` itself retires (B7) |
| B4 | `memory/consolidate.py` | imports `lynx/tools/lynx_wifi_v19_contact.ssh_command`; `MEMORY_DIRS` and `SEEDS` for Lynx only | the common SSH helper (A8) plus the contact book; per-Noob values from each Noob's `noob.json` |
| B5 | `harness.py` | puts `/noobia/lynx/tools` on `sys.path` (for `stream_logger`) | goes away with A6 |
| B6 | `services/detect/service.py` | Bayer and CAMSV decoding for Lynx's camera | **stays as it is, on purpose.** The decoder lives in Lynx's files (`lynx/tools/camera/lynx_camera_c1_wrapper.py`). The shared Nexus detect service only mounts it as `/detect_bayer` and imports it lazily. That is rule 3's plug-in shape. |
| B7 | `profile.py` (+ `test_profile.py`), `route.py` | superseded by `noob.py` (config) and `agent.backend` / `noob.brain_backends` (inference) | retire: `profile.py` is used only by `agent/test_agent_subsystem.py`, `route.py` only by `bench/runner.py`; switch those, then delete |
| B8 | `memory/notes.py` | the old `notes.db` API that `store.py` (`memory.db`) replaced | retire after `boot.py`, `consolidate.py`, `lifestory.py` and `nexus_web/noob_profile.py` use `store.py` |
| B9 | `services/detect/camera_sense.py` | an early Lynx camera sense; her real one is `lynx/senses/camera/` | delete, with its one use in `test_detect_service.py` |
| B10 | `bench/runner.py` | target `lynx` and her tool names | parameterize by `noob.json`; stays in common, because the benchmark is for every Noob |
| B11 | `common/autonomy/test_config_snapshot.py` | tested a Lynx tool | **done 2026-12-03**: now `lynx/tools/test_lynx_config_snapshot.py` |

**T1 source audit, 2026-12-04:** B1, B2, B4, B5 and B10 were neutralized or
moved in the repository. Shared identity and paths now come from the Noob
profile or explicit parameters. `bench/runner.py` moved to
`lynx/tools/bench/runner.py`: its B01-B21 evidence is Lynx-specific. The
unused early camera sense (B9) now requires an explicit detector URL; it is
generic test support. Legacy `profile.py` and `route.py` remain for callers,
but their implicit defaults are neutral. A second offline profile probe and
the exact setup steps are in `REUSE-CHECKLIST.md`. Device-side replacement is
still governed by H6 packets below.

`services/hear` lists Noobia's names (Lynx, Tom, the Noobs) as a Whisper prompt.
That's shared vocabulary, not a Lynx function, so it stays.

## C. Linux-generic code in Lynx's folder: moves to common (rule 5)

Audit by Gwyn, 2026-12-12, of `lynx/senses/`. The target is a new
`common/autonomy/senses/<name>/`, built on `sensekit`, with every Lynx value
(name, `/var/log/lynx`, `/etc/lynx/*`, `lynx-status`) coming from `noob.json`.

| # | Lynx source | Why it is Linux, not Lynx | Lynx-only part that stays |
|---|---|---|---|
| C1 | `senses/nexus/` | TCP probe of Nexus | none (address from the contact book) |
| C2 | `senses/network/` | `ip neigh` / `/proc/net/arp` | none |
| C3 | `senses/netwatch/` | `ip`, `iw`, `/etc/resolv.conf` | none (`iw` optional: Argus is wired) |
| C4 | `senses/telepathy/` | fellow Noobs on the LAN | none |
| C5 | `senses/security/` (security + guard) | log, port-scan, auth, integrity, resource and endpoint watching | her list of watched files (dropbear, inittab) and trusted endpoints, into `noob.json` |
| C6 | `senses/solitude/`, `senses/inspiration/` | timers over her logs and power mode | her words; paths into `noob.json` |
| C7 | `senses/agent/` | the S5 agent action view | none. **Moved 2026-12-21** to `common/autonomy/agent_action.py`; proven on Argus (journald, ident `noobia-agent`); Lynx keeps her installed copy until her packet |
| C8 | `senses/wifi/` | `iw` signal, `/sys/class/net/*/carrier` | the `lynx-status` read. **Written 2026-12-21:** `common/autonomy/senses/wifi.py`, proven read-only on Argus (wlan0 -39 dBm) |
| C9 | `senses/power/` | thermal zones in `/sys/class/thermal` | battery and gauge (`lynx-status`). **Written 2026-12-21:** `common/autonomy/senses/thermal.py`, proven read-only on Argus (cpu-thermal 45.2 C) |
| C10 | `senses/bluetooth/` | BlueZ discovery | none: `lynx-netintel` is only named in a comment. **Written 2026-12-21:** `common/autonomy/senses/bluetooth.py`, proven read-only on Argus (BlueZ answers, adapter powered) |
| C11 | `tools/dns/lynx_dns_trial.sh`, `lynx-unbound-dot.conf` | `common/autonomy/dns/trial.py` starts a private Unbound instance and checks its DoT sockets through `/proc` | Trial state, upstreams and ports come from `noob.json`. The original Lynx proof packet keeps its pinned sources. |
| C12 | `tools/agent/` shims and `lynx_agentctl.py` | The agent engine already lives in `common/autonomy/agent/`; its launcher and queue submit/status/result/cancel interface apply to every Noob | OpenRC service control, Lynx service names, paths and device tools. **Written 2026-12-21:** `common/autonomy/agent/ctl.py` (openrc or systemd, paths from the environment); a submitted prompt is read whole (her installed `lynx-agentctl` still cuts at 8001 characters; her shim comes with her packet). Not proven on Argus: he has no agent queue; Lynx switches in a packet |
| C13 | `tools/config_snapshot/lynx_config_snapshot.py` | Named-path snapshots, hash diffs and restore drills work on any Linux host with Python | her path list, backup store and contact route move to configuration; prove on Argus first. **Written 2026-12-21:** `common/config_snapshot/` (`noobia-config-snapshot PROFILE`), proven on Argus (snapshot, diff, drill) and matching Lynx's 134 files read-only; her timer switches in a reviewed step |

These stay Lynx's: touch, camera, light, magnet, motion, proximity, slider,
hearing and cell (her phone hardware and modem).

The rule-5 audit is complete. C11-C13 describe source placement; moving code
and changing installed services remain separate, reviewed work.

For C11, use a v2 `noob.json` with a `dns_trial` object. Set `state` to a
private directory the operator owns, `listen_port` to a free high port
(default 1053), and `upstreams` to objects with `address` and `tls_name`.
`upstream_port` defaults to 853 and `duration` to 120 seconds. Run
`python3 common/autonomy/dns/trial.py enable --config PATH` as an
unprivileged user with Unbound, `unbound-checkconf` and `dig` available.
Use `status` to check the trial or `disable` to end it early. The proof
queries its loopback listener directly and leaves the system resolver alone.

**Order.** A common sense is written once, proven first on Argus (his Watcher
stage 1, `WATCHER-OF-NOOBIA.md`), then Lynx switches to it in a packet with
H6a. Until her packet, her installed copies keep running as they are, and her
old packet documents stay as historical records.

## Order

1. **Repo-only, no device:** A7, A8, B7, B9, B10, B11 (done).
2. **H6a:** senses on sensekit (A1). This is the biggest step, and it's where
   Banshee's sense work is. Coordinate in `lynx/LYNX_LOCK.md`.
3. **H6b:** agent edge (A2-A4, B1, B2) in one packet, because they meet in the
   adapter.
4. **H6c:** reflex tool and stream logger (A5, A6, B5), with Banshee's debug
   screen.
5. **H6d:** memory and continuity cleanup (B3, B4, B8).

When this is done, a new Noob is one `noob.json` plus its own readers and words,
which is HARNESS.md step H5.

## Applied today: semantic memory (packet LNX-MEM2)

Built to the rule from the start:
- The search engine is common (`memory/semantic.py`), and so is the note tool.
- Lynx's only part is her tool manifest, `recall_memory`, in
  `lynx/tools/memory/`.
- Nothing names Lynx: the database, endpoints and key all come from `noob.json`.
