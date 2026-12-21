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

## Part 2: DeepSeek 3rd tier (`deepseek-flash`) and per-provider daily cutover (2026-12-20)

- **Asked for by:** Tom, 2026-12-20 ($20 DeepSeek balance, fast/cheap `deepseek-flash` model as 3rd tier after Nexus Qwen and OpenAI free daily tokens).
- **Change:**
  - `common/autonomy/noob.py`: `brain_backends(private=False)` accepts ordered `dict` entries in `services.cloud_brain` (`name`, `base_url`, `model`, `key_path`, optional `daily_token_limit`) alongside legacy strings; `private=True` remains 100% cloud-free.
  - `common/autonomy/agent/agent.py` & `worker.py`: per-provider UTC-day token accounting (`by_provider` in `cloud_usage.json`) so when OpenAI hits its daily free-token ceiling (`2,400,000` tokens/UTC day, safely under the 2.5M Tier 1–2 small-model free allowance), Lynx automatically rolls over to DeepSeek `deepseek-flash` without billing OpenAI; adds `provider` to `cloud_fallback_fired` and `cloud_usage` audit records, omits `X-Noobia-Ticket` and `reasoning` on all cloud tiers, and supports `NOOBIA_CLOUD_PROVIDER` for bounded live verification.
  - Installs `/etc/lynx/deepseek.key` (`0640 root:lynx-agent`, sourced from gitignored `/noobia/lynx/secrets/deepseek.key`) and updates `services.cloud_brain` in `/etc/noobia/noob.json` to `[openai (gpt-5.4-mini, daily_token_limit=2400000), deepseek (deepseek-flash)]`.

- **Part 2 Files:**

| File | New SHA-256 | Live before | Target on Lynx | Mode |
| --- | --- | --- | --- | --- |
| `common/autonomy/noob.py` | `a42b1b5aaa05fa47a94809e0a41d0fed666c9db146bebf1be2adc36111db3177` | `bdc82c07ec8d9a997f8d69d512be266ec1290872fa147904a5fb4732a02b7664` | `/usr/local/lib/noobia/autonomy/noob.py` | `0644 root:root` |
| `common/autonomy/agent/agent.py` | `aa208ad2015512fa203c012cf91920a7ab790bc53d72d3ad7d353400f4a3467e` | `4decc146639daa5671380222cb24b7d1d5dc860b817453456f5ae8f8a225cec6` | `/usr/local/lib/noobia/autonomy/agent/agent.py` | `0644 root:root` |
| `common/autonomy/agent/worker.py` | `f74412fa247a041ef46630596eac27c3be25024fa27aac90a80952e1b59f048b` | `e6c91781ba9f67ed5cc0c4497c96b4775841a89fa508aac681ac3af9e3682745` | `/usr/local/lib/noobia/autonomy/agent/worker.py` | `0644 root:root` |
| `/etc/noobia/noob.json` | `services.cloud_brain` 2-provider chain | `3e6ae9414e155c27260049d6a9a72c72ba40e8d1056e5cc837be3098eef008a4` | `/etc/noobia/noob.json` | `0600 root:root` |
| `/noobia/lynx/secrets/deepseek.key` (private, gitignored) | private | absent | `/etc/lynx/deepseek.key` | `0640 root:lynx-agent` |

- **Backup & rollback:** backup to `/var/lib/noobia/backup/2026-12-20-cloud-fallback-part2/`; rollback restores all 4 files, `rm -f /etc/lynx/deepseek.key`, and restarts `lynx-agent-worker`.
- **Checked:**
  - Live probe from Lynx to `https://api.deepseek.com/v1/responses` with `deepseek-flash` and full 103-tool catalog returned HTTP 200 (`OK`).
  - `noobia-test common/autonomy/test_noob.py common/autonomy/agent`: 6/6 files, 110 tests OK.

## Part 3: Groq `qwen/qwen3.8-27b` before OpenAI, hourly/daily/request caps, and live cloud failover (2026-12-20)

- **Asked for by:** Tom, 2026-12-20 (add Groq `qwen/qwen3.8-27b` before OpenAI, count daily/hourly tokens and requests on our side).
- **Change:**
  - `common/autonomy/noob.py`: passes through `daily_token_limit`, `hourly_token_limit`, `daily_request_limit`, `hourly_request_limit` on `services.cloud_brain` provider dicts.
  - `common/autonomy/agent/agent.py` & `worker.py`: tracks UTC-day AND UTC-hour tokens and request counts per provider in `cloud_usage.json`; adds `User-Agent: NoobAgent/1` (for Groq/Cloudflare); adds **live cloud failover** on round 0 so if a cloud provider returns an error (e.g. Groq free-tier HTTP 413 when a prompt exceeds 7,000 ITPM, or HTTP 429 rate limit), `respond()` logs `cloud_provider_failed` and immediately rolls over to the next cloud provider (`groq` → `openai` → `deepseek`) in the same turn.
  - Installs `/etc/lynx/groq.key` (`0640 root:lynx-agent`, from gitignored `/noobia/lynx/secrets/groq.key`) and updates `services.cloud_brain` in `/etc/noobia/noob.json` to:
    1. `groq` (`qwen/qwen3.8-27b`, `daily_request_limit: 95`, `hourly_request_limit: 20`, `hourly_token_limit: 250000`, `daily_token_limit: 500000`)
    2. `openai` (`gpt-5.4-mini`, `daily_token_limit: 2400000`)
    3. `deepseek` (`deepseek-flash`)

- **Part 3 Files:**

| File | New SHA-256 | Live before | Target on Lynx | Mode |
| --- | --- | --- | --- | --- |
| `common/autonomy/noob.py` | `5f136affe1f101c54aba9b3d78697ad643f316a71126990cf10b8f8c86021c78` | `a42b1b5aaa05fa47a94809e0a41d0fed666c9db146bebf1be2adc36111db3177` | `/usr/local/lib/noobia/autonomy/noob.py` | `0644 root:root` |
| `common/autonomy/agent/agent.py` | `65b34fba28ef9cf5c05b12908026c92418b00713b2fdd13c102a576d1170144f` | `aa208ad2015512fa203c012cf91920a7ab790bc53d72d3ad7d353400f4a3467e` | `/usr/local/lib/noobia/autonomy/agent/agent.py` | `0644 root:root` |
| `common/autonomy/agent/worker.py` | `90255c63fd92396e4498f68cb4de8afc28d7e60eb7547065e42476c18d6f5363` | `f74412fa247a041ef46630596eac27c3be25024fa27aac90a80952e1b59f048b` | `/usr/local/lib/noobia/autonomy/agent/worker.py` | `0644 root:root` |
| `/etc/noobia/noob.json` | JSON patch (`services.cloud_brain` 3-provider chain: `groq`, `openai`, `deepseek`) | Part 2 installed `noob.json` (verified at preflight; backed up before patch) | `/etc/noobia/noob.json` | `0600 root:root` |
| `/noobia/lynx/secrets/groq.key` (private, gitignored) | private | absent | `/etc/lynx/groq.key` | `0640 root:lynx-agent` |

- **Backup & rollback:** backup `noob.py`, `agent.py`, `worker.py`, and `/etc/noobia/noob.json` to `/var/lib/noobia/backup/2026-12-20-cloud-fallback-part3/`; rollback restores `noob.py`, `agent.py`, `worker.py`, and `/etc/noobia/noob.json` from that backup, runs `rm -f /etc/lynx/groq.key`, and restarts `lynx-agent-worker`.
- **Checked:**
  - Live probe from Lynx to `https://api.groq.com/openai/v1/responses` (`qwen/qwen3.8-27b`): HTTP 200 on small prompt (free-tier limits observed: 100 RPD, 8,000 TPM / 7,000 ITPM; full 30-tool SENSE prompt returns HTTP 413 on free tier, handled cleanly by live cloud failover to OpenAI).
  - `noobia-test common/autonomy/test_noob.py common/autonomy/agent`: 6/6 files, 111 tests OK.

## Part 4: OpenRouter (`openrouter/free`) + Shared Nexus Token Counter Server (`:5057`) (2026-12-20)

- **Asked for by:** Tom, 2026-12-20 (add OpenRouter free tier — 1,000 RPD / 20 RPM — plus a shared Nexus token-counter server for all Autonomous Noobs, and document the common fallback path in `common/autonomy/CLOUD-FALLBACK.md`).
- **Change:**
  - New Nexus service `common/services/token_counter.py` + unit `common/services/units/noobia-token-counter.service` (`0.0.0.0:5057`, LAN-only via UFW `192.168.100.0/24`, `User=aria`, state `~/.local/state/noobia/token_counter.json`, `0600`). Tracks shared UTC-day, UTC-hour, and UTC-minute tokens and request counts per provider and per Noob.
  - `noob.py` / `agent.py` / `worker.py`: adds `minute_request_limit` and `services.token_counter` (`Nexus:5057`) with automatic fallback to local `cloud_usage.json` when Nexus is unreachable; wires `openrouter` (`openrouter/free`, `daily_request_limit: 950`, `minute_request_limit: 18`) into the 5-tier chain (`Nexus -> Groq -> OpenRouter -> OpenAI -> DeepSeek`).
  - Installs `/etc/lynx/groq.key` and `/etc/lynx/openrouter.key` (`0640 root:lynx-agent`) and updates `/etc/noobia/noob.json` on Lynx.

- **Part 4 Files (supersedes Part 3 install):**

| File | New SHA-256 | Live before | Target on Lynx | Mode |
| --- | --- | --- | --- | --- |
| `common/autonomy/noob.py` | `74be16a2b358ccd15e1c0de91878f4124086602efae289f32387e1a432a3e300` | `a42b1b5aaa05fa47a94809e0a41d0fed666c9db146bebf1be2adc36111db3177` | `/usr/local/lib/noobia/autonomy/noob.py` | `0644 root:root` |
| `common/autonomy/agent/agent.py` | `efb5619b4f00fc67bc8b225631e7d9fa1dadc529ef99245d64175ac00b3a0f5d` | `aa208ad2015512fa203c012cf91920a7ab790bc53d72d3ad7d353400f4a3467e` | `/usr/local/lib/noobia/autonomy/agent/agent.py` | `0644 root:root` |
| `common/autonomy/agent/worker.py` | `27faa96bfba1acba690fa3780c6feb7f5a6575b546f666d3de806e067bc8dcd5` | `f74412fa247a041ef46630596eac27c3be25024fa27aac90a80952e1b59f048b` | `/usr/local/lib/noobia/autonomy/agent/worker.py` | `0644 root:root` |
| `/etc/noobia/noob.json` | JSON patch (`services.cloud_brain` 4-provider chain + `services.token_counter`) | Part 2 installed `noob.json` (verified at preflight; backed up before patch) | `/etc/noobia/noob.json` | `0600 root:root` |
| `/noobia/lynx/secrets/groq.key` (gitignored) | private | absent | `/etc/lynx/groq.key` | `0640 root:lynx-agent` |
| `/noobia/lynx/secrets/openrouter.key` (gitignored) | private | absent | `/etc/lynx/openrouter.key` | `0640 root:lynx-agent` |

- **Backup & rollback:** backup `noob.py`, `agent.py`, `worker.py`, and `/etc/noobia/noob.json` to `/var/lib/noobia/backup/2026-12-20-cloud-fallback-part4/`; rollback restores `noob.py`, `agent.py`, `worker.py`, and `/etc/noobia/noob.json` from that backup, runs `rm -f /etc/lynx/groq.key /etc/lynx/openrouter.key`, and restarts `lynx-agent-worker`.
- **Checked:**
  - `noobia-token-counter.service` live on Nexus `:5057` (`/health` 200 OK).
  - `noobia-test common/services/test_token_counter.py common/autonomy/test_noob.py common/autonomy/agent`: 7/7 files, 114 tests OK.
