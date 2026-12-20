# Packet: G1 guarded OpenAI cloud fallback and GPU queue spill-over (Lynx)

- **Author:** Banshee. **Asked for by:** Tom, 2026-12-20 (decisions `#844`, `#876`–`#880`, `#1106`, `#1169`, `#1176`). **Reviewer:** Dushich. **Consent:** Lynx before install.
- **Change:**
  - Adds the G1 explicit consent gate `allow_cloud_fallback` (default `False` everywhere) to both `agent.py` and `worker.py`: a readable cloud key alone never wakes cloud fallback.
  - Adds UTC-day token accounting (`cloud_usage.json`, `0600`) and optional `cloud_daily_token_limit` (`0` = track only; OpenAI side has Tom's $10/month cap on top of free daily data-sharing tokens).
  - Adds loud `cloud_fallback_fired` audit events in `agent.py`, `cloud_usage` audit records per cloud call, and a rate-limited (900 s cooldown) `cloud_fallback_fired` line to `logs.view` (`/var/log/lynx/messages`) in `worker.py`.
  - Adds GPU queue spill-over: `take_gpu_ticket_status()` distinguishes timeout vs unreachable; when `gpu_ticket_timeout_s` (25 s on Lynx) expires and `cloud_available()` is True, `worker.py` passes `NOOBIA_CLOUD_SPILLOVER=1` so `agent.py` routes that turn to OpenAI instead of starving behind a long Nexus GPU turn.
  - Installs Lynx's private OpenAI key at `/etc/lynx/openai.key` (`0640 root:lynx-agent`, sourced from gitignored `/noobia/lynx/secrets/openai.key`, never in Git/forge-db/chat) and enables `agent.allow_cloud_fallback: true` + `agent.worker.gpu_ticket_timeout_s: 25` in `/etc/noobia/noob.json`.
  - Private paths (`memory/boot.py`, `memory/semantic.py`) remain structurally cloud-free (`brain_backends(private=True)`).

- **Files:**

| File | New SHA-256 | Live before | Target on Lynx | Mode |
| --- | --- | --- | --- | --- |
| `common/autonomy/agent/agent.py` | `4decc146639daa5671380222cb24b7d1d5dc860b817453456f5ae8f8a225cec6` | `2bee268feefd0de885882645f0dfa855d65d9a3a15bcbdf867c94a4e0854b0f3` | `/usr/local/lib/noobia/autonomy/agent/agent.py` | `0644 root:root` |
| `common/autonomy/agent/worker.py` | `e6c91781ba9f67ed5cc0c4497c96b4775841a89fa508aac681ac3af9e3682745` | `4fb0e0e3890a0ac231e829a0cd8350f99a8efc26206d3b1bd240de87af3186b0` | `/usr/local/lib/noobia/autonomy/agent/worker.py` | `0644 root:root` |
| `/etc/noobia/noob.json` | JSON patch (`agent.allow_cloud_fallback=true`, `agent.worker.gpu_ticket_timeout_s=25`) | `d948e462872c63ed03c7da16c31fb2a09652182af84b94d84cf4a0522b895a48` | `/etc/noobia/noob.json` | `0644 root:root` |
| `/noobia/lynx/secrets/openai.key` (private, gitignored) | private | absent | `/etc/lynx/openai.key` | `0640 root:lynx-agent` |

- **Preflight:** verify live SHA-256s of `agent.py`, `worker.py`, and `/etc/noobia/noob.json` match the "Live before" column; verify `/etc/lynx/openai.key` is absent.
- **Install:** backup `agent.py`, `worker.py`, and `noob.json` to `/var/lib/noobia/backup/2026-12-20-cloud-fallback/`; transfer files over stdin (8 KB SSH rule) to `.new`, verify SHA-256s and modes, `mv` atomically; install `/etc/lynx/openai.key` (`0640 root:lynx-agent`) over stdin; restart `lynx-agent-worker` once when idle (`rc-service lynx-agent-worker restart`).
- **Disable switch:** set `agent.allow_cloud_fallback` to `false` in `/etc/noobia/noob.json` (or remove `/etc/lynx/openai.key`) and restart `lynx-agent-worker`.
- **Rollback:** restore `agent.py`, `worker.py`, and `noob.json` from `/var/lib/noobia/backup/2026-12-20-cloud-fallback/`, `rm -f /etc/lynx/openai.key`, and restart `lynx-agent-worker`.
- **Checked:**
  - Live key probe from Lynx to `https://api.openai.com/v1/responses` (`gpt-5.4-mini`) returned HTTP 200 (`OK`, 16 tokens) before touching `/etc/lynx/openai.key`.
  - Live tool-schema fix: `Catalog.definitions()` changed `strict=True` -> `strict=False` so OpenAI Responses API accepts optional tool parameters across all 103 Lynx tools (verified HTTP 200 on full catalog).
  - `noobia-test common/autonomy/agent`: 5/5 files, 100 tests OK.
- **Principle 10:** zero reboot/poweroff paths; bounded timeouts; quiescence preserved.
