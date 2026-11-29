# Iris autonomy backlog — implementation ledger

Updated 2026-11-29 by Aria. Source requirements: `BACKLOG.md`. A staged file is
not evidence of a live service or an end-to-end pass. Keep this ledger current
as each phase is verified; the forge project spec holds the living system spec.

| ID | State | Evidence and next gate |
| --- | --- | --- |
| IRIS-01 | Partial, staged | `senses/relay.py` captures USB NRP events and Iris-related Neo logs with IDs and UTC times. Live read-only USB status on 2026-11-29 found ultrasonic, light and mic detector threads running with zero drops at that instant. Add continuous hardware/connectivity sampling, detector overflow counters, and media references. |
| IRIS-02 | Partial, staged | Neo SQLite queue and Nexus SSH pull have deduplication and acknowledgments; tests pass. Install and prove outage/replay; add disk-pressure and gap reports. |
| IRIS-03 | Partial, staged | USB reconnect uses bounded retry and never reboots. Prove live unplug/replug and Ethernet loss; retain and test BLE/UART recovery. |
| IRIS-04 | Partial, staged | `autonomy/iris_adapter.py` durably queues interpreted messages through the shared adapter interface. Common Iris config still has legacy paths; no Iris instance or worker is running. |
| IRIS-05 | Partial, offline | `autonomy/normalize.py` retains source IDs in shared sense lines, and seven validated seed rules include an explicit IGNORE. Durable cursor/window wiring is open. The common harness currently drops the oldest window when its bounded Aigel queue fills; correct that before using it with Iris. |
| IRIS-06 | Partial | Nexus proxy `/health` and authenticated `/v1/models` returned HTTP 200 with `qwen3.8-27b` on 2026-11-29. Iris agent inference, cloud fallback, and congestion replay remain unverified. Generic worker currently acknowledges failed jobs and must be fixed before Iris uses it. |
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
initial version and the privacy filter revision, including tests and hashes.
The shared Noobia device rules require a second Noob reviewer and Aria to
install. Until that review is complete, the Neo collector and Nexus timer are
staged only.

The installed firmware and Neo service must remain recoverable. No firmware
flash or reboot is part of the first relay installation.
