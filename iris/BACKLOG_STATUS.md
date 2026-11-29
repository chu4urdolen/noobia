# Iris autonomy backlog — implementation ledger

Updated 2026-11-29 by Aria. Source requirements: `BACKLOG.md`. A staged file is
not evidence of a live service or an end-to-end pass. Keep this ledger current
as each phase is verified; the forge project spec holds the living system spec.

| ID | State | Evidence and next gate |
| --- | --- | --- |
| IRIS-01 | Partial, live | The Neo collector began capturing USB NRP events and selected Neo logs on 2026-11-29. ESP ping still works. Add continuous hardware/connectivity sampling, overflow counters, and media references. |
| IRIS-02 | Partial, live | Nexus sync timer is active. Neo buffered events while it was stopped; Nexus pulled them after restart. Nexus had 20 distinct IDs for 20 rows. Add disk-pressure reporting and a longer outage trial. |
| IRIS-03 | Partial, live | Collector reconnects after command-client preemption without reboot. Dushich passed the singleton boot wrapper and the `@reboot` entry is installed alongside reverse SSH. A post-reboot start, physical USB unplug/replug and Ethernet loss still need proof; retain/test BLE and UART recovery. |
| IRIS-04 | Partial, live manual | `autonomy/iris_adapter.py` and `pump.py` use a deterministic job ID per relay event; crash/replay test passes. `worker.py` retained a failed inference job, then produced one local reply and stored it in `responses.sqlite3` before marking the job done. Shared Iris config now points into `/noobia` and validates, but its file view is not used while the SQLite pump owns the source. Periodic worker timer awaits Dushich review and enablement. |
| IRIS-05 | Partial, live | Eight validated patterns include IGNORE and the observed `mic_loudness_rise`; `pump.py` routes matched and unmatched rows to Iris's durable queue, with raw rows retained. The first actual ESP microphone event reached the Nexus queue. A 10-second USB handoff debounce recorded 218 transient links without flooding Iris. Time/count/priority windows and Aigel routing remain. Common harness queue overflow is still lossy, so Iris uses the relay DB as its durable source. |
| IRIS-06 | Partial, local verified | Nexus proxy health/models returned HTTP 200. One real queued sense job completed through local Qwen: 301 bytes of final reply stored; a first attempt with `max_tokens=250` yielded no final text and remained pending, so worker now uses 1024. Cloud fallback route and prolonged inference congestion remain unverified. |
| IRIS-07 | Partial | `AGENTS.md` establishes identity and stewardship. Tool knowledge and running independent agent remain open. |
| IRIS-08 | Partial | Existing `irisctl` and MCP expose a small typed subset. Complete bounded hardware coverage with safe actuation policy. |
| IRIS-09 | Open | Action IDs and durable sensory feedback have not been wired. |
| IRIS-10 | Open | No persistent Neo regex-to-script rule engine installed. |
| IRIS-11 | Partial, offline | Reusable `esp/common/tools/noob_vm_asm.py` assembles and validates the 12 existing `.asm` listings byte-identically. Live CAPS/native compatibility and deployment integration remain. |
| IRIS-12 | Open | Remote VM workflow needs backup, staging, verification and rollback around the assembler. |
| IRIS-13 | Open | Neo service coding and deployment workflow needs staging, review and rollback. |
| IRIS-14 | Open | Independent Iris coding agent and request/result bridge are not running. |
| IRIS-15 | Open | Separate Iris memory, processing markers and semantic recall are not running. |
| IRIS-16 | Partial | `JOURNAL.md` exists; Iris must write her own entries. Argus collection remains paused. |
| IRIS-17 | Open | Deterministic repair, Aigel diagnosis and Aria escalation need a tested hierarchy. |
| IRIS-18 | Open | Human speaker/LED/IR checks, Hall wiring, USB cycling, coexistence and sustained tests remain. |
| IRIS-19 | Open | No complete autonomous perception-to-feedback demonstration yet. |
| IRIS-20 | Open | No autonomous development and deployment demonstration yet. |
| IRIS-21 | Open | Outage, replay, rollback and local-stop acceptance not yet exercised. |

## Current deployment gate

The senses relay install packet is `senses/INSTALL.md`. Dushich passed the
relay payload and privacy filter. Noob explicitly waived the second reviewer
for this task. Nexus timer is installed and Neo collector is running for the
current boot. Neo sudo and user linger are unavailable; root-free cron boot
wrapper passed Dushich's review and is installed as a single `@reboot` entry.
The boot path still needs observation after a future Neo reboot; no reboot was
performed for this check.

The installed firmware and Neo service must remain recoverable. No firmware
flash or reboot is part of the first relay installation.

The Nexus autonomy install packet is `autonomy/INSTALL.md`. Its services and
timers are staged but not installed while Dushich's queue review is pending.
