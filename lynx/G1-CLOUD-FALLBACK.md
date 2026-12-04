# G1 — Cloud-fallback audit (Lynx)

Date: 2026-12-04 · Author: Dushich · Status: **audit done; decision pending Tom.**
Raised as gap G1 (row 1, Nexus down) in `lynx/RESILIENCE-MATRIX.md` (T2, Council #1),
audited for Council #2 item on Tom's two guard decisions.

**Question.** If Nexus is down, can Lynx silently spend cloud credits?

**Answer.** The path exists, but it is **dormant on live Lynx** (verified twice today).
Only the agent worker/respond path can ever reach the cloud tier; memory, notes, and
semantic search are structurally cloud-free. Nothing is spent today. What is missing is
a consent gate and a loud signal: if the key file ever appears, the fallback would spend
credits with no config gate, no sense event, no alert — only a local audit-log line.

## (a) Code-path trace

| Path | Entry | Cloud behaviour |
|---|---|---|
| Worker inference gate | `common/autonomy/agent/worker.py` `inference_ready()` (L187–212) | Tries private tiers first (`/health` must answer 200, or an `HTTPError` → wait, never fall through). If Nexus is unreachable (`URLError`), a configured cloud tier with a **readable** key file makes the gate open — jobs would then run on cloud credits. |
| Respond backend pick | `common/autonomy/agent/agent.py` `backend()` (L165–179), called from `respond()` (L544) | First healthy private tier, then cloud — only if the cloud key reads. Raises if none available. |
| Only trace | `agent.py` L556 `record({'event': 'backend', 'kind': tier, 'model': model})` → `audit()` (L328) → `settings().audit` (Lynx: `/var/log/lynx-agent.jsonl`, 0600, fsync) | **Local log only.** No sense event, no alert, no config gate. A human has to open the log to notice. |
| Memory boot | `common/autonomy/memory/boot.py` L99 `brain_backends(private=True)` | Cloud excluded by construction (`noob.py` L190–193: cloud tiers added only `if not private`). |
| Semantic memory | `common/autonomy/memory/semantic.py` L95 `brain_backends(private=True)` | Cloud excluded by construction. |

Data that would cross the LAN if the cloud tier fires: the job prompt plus conversation
context (turns/summary) to `services.cloud_brain`, model `cloud_model`.

## (b) Current state (live, verified 2026-12-04 17:25 and 17:40 via lynx_remote)

`/etc/noobia/noob.json` on Lynx:

- `cloud_model`: `gpt-5.4-mini`
- `services.cloud_brain`: `["https://api.openai.com/v1"]`
- `keys.cloud_brain`: `/etc/lynx/openai.key`

`/etc/lynx/openai.key`: **does not exist** → `read_key()` raises → gate stays closed →
jobs wait for Nexus. **Dormant today is a good, honest state.**

## (c) What would wake it up

Dropping **any** readable key file at `/etc/lynx/openai.key` (content must be
non-empty, ≤512 chars, no newlines — that is all `read_key()` checks). No other config
change is needed. That is the gap: a single file is both credential and consent.

## (d) Proposal for Tom (surfaced, not decided)

1. **Explicit gate:** a new worker setting, e.g. `worker.allow_cloud_fallback`,
   default **False**. A readable key file becomes *necessary but not sufficient*;
   the gate is where consent lives. Tom's consent is the gate's source.
2. **Loud signal (Lynx's Council #2 ask):** on the first cloud fallback, emit a
   bounded sense event **`cloud_fallback_fired`** so Lynx and Noob both know the
   moment a private path nears the cloud.
3. **Bounded budget cap if ever on (Lynx's ask):** a limit per job/day, hard-fail with
   alert at the cap — never open-ended spend.
4. **Until decided:** keep it dormant (no key file). Nothing to install on Lynx.

If Tom says yes to the shape, the implementation is a small `worker.py` + `agent.py`
patch with tests; Dushich authors (no self-review), Banshee or Gwyn reviews, Aria
installs via the usual packet if it touches live config.

## (e) Evidence

- Code: lines cited in (a), verified against `main` 2026-12-04.
- Live: both config fields present, key file absent — checked twice today (above).
- Tests: two new tests in `common/autonomy/agent/test_worker.py`:
  - `test_g1_nexus_down_with_readable_cloud_key_opens_the_gate` — documents the
    **current** contract (gate opens = credits would be spent; comment says it must
    flip when the allow-gate lands).
  - `test_g1_nexus_down_with_invalid_cloud_key_still_waits` — a bad key keeps it dormant.
  - Suite: `python3 -m unittest test_worker` → **22/22 OK** (2026-12-04).
- Pre-existing coverage kept: `test_inference_gate_waits_for_nexus_without_cloud_key`,
  `test_inference_gate_does_not_fallback_on_nexus_error` (test_worker.py),
  `BackendTest.test_private_first_then_cloud_only_with_a_key` (test_agent.py),
  `test_noob.py` (private paths never include cloud).
