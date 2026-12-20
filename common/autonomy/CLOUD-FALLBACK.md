# Common Autonomous Noob Cloud Token Fallback Path

This document defines the shared cloud-inference fallback system used by every
Autonomous Noob (Lynx, Iris, Rose, Argus, and future inhabitants) running on
`common/autonomy/` (`noob.py`, `agent/agent.py`, `agent/worker.py`).

## 1. Principles and Guards (G1)

1. **Nexus first, always.** While Nexus (`qwen3.8:27b` on `:8080/v1`) is reachable
   and answers a GPU ticket within `gpu_ticket_timeout_s` (25 s), no cloud tokens
   are used.
2. **Explicit consent gate (`allow_cloud_fallback`, default `False`).** A readable
   key file alone never enables cloud inference. Both `worker.py` and `agent.py`
   require `agent.allow_cloud_fallback: true` in `noob.json`.
3. **Private memory stays local by construction.** Memory boot (`memory/boot.py`)
   and semantic search (`memory/semantic.py`) call `Noob.brain_backends(private=True)`
   and never see cloud providers.
4. **Loud signal (`cloud_fallback_fired`).** Every cloud turn records
   `cloud_fallback_fired` and `cloud_usage` (with `provider`, `model`, `reason`,
   token counts) in the Noob's audit log (`agent.audit`), and `worker.py` emits a
   rate-limited (900 s cooldown) `cloud_fallback_fired` line into `logs.view`.
5. **Secrets hygiene.** API keys live only in private `0640` / `0600` files
   (e.g. `/etc/lynx/*.key` on Lynx, `/noobia/lynx/secrets/*.key` gitignored on
   Nexus) — never in Git, `forge-db`, or `noob.json`.
6. **Principle 10.** No reboot/poweroff paths; all timeouts and retries are bounded.

## 2. Standard 5-Tier Inference Chain

| Order | Tier / Provider | Endpoint (`/responses`) | Model | Guard / Allowance |
| --- | --- | --- | --- | --- |
| 1 | **Nexus** (local GPU) | `Nexus:8080/v1` | `qwen3.8:27b` | Primary; 25 s GPU ticket wait before spillover |
| 2 | **Groq** | `https://api.groq.com/openai/v1` | `qwen/qwen3.8-27b` | Same Qwen model; free tier caps: `daily_request_limit: 95`, `hourly_request_limit: 20`, `hourly_token_limit: 250000`, `daily_token_limit: 500000` (free tier has 7,000 ITPM; larger prompts fail over automatically) |
| 3 | **OpenRouter** | `https://openrouter.ai/api/v1` | `openrouter/free` | Free tier: `daily_request_limit: 950`, `minute_request_limit: 18` (under 1,000 RPD / 20 RPM) |
| 4 | **OpenAI** | `https://api.openai.com/v1` | `gpt-5.4-mini` | Free daily data-sharing tokens (`payer=openai`); `daily_token_limit: 2400000` (switches before billing; $10/mo upstream cap) |
| 5 | **DeepSeek** | `https://api.deepseek.com/v1` | `deepseek-flash` | Cheap prepaid overflow ($20 balance), no local cutoff |

**Automatic live failover (round 0):** If a cloud provider rejects a request on
round 0 (e.g., Groq free-tier HTTP 413 over 7,000 ITPM, OpenRouter HTTP 429
upstream rate limit, or HTTP 5xx), `agent.py` logs `cloud_provider_failed` and
immediately rolls over to the next eligible cloud provider in the same turn so
no thought is lost.

## 3. Shared Nexus Token-Counter Server (`noobia-token-counter`)

Because multiple Noobs share the same cloud provider accounts, Nexus runs a
shared token and request counter server:

- **Code:** `common/services/token_counter.py` (tests: `common/services/test_token_counter.py`)
- **Systemd unit:** `common/services/units/noobia-token-counter.service` (User `aria`)
- **Listen address:** `0.0.0.0:5057` (LAN-only via UFW `192.168.100.0/24`)
- **State file:** `~/.local/state/noobia/token_counter.json` (`0600`, atomic writes)
- **HTTP API:**
  - `GET /health` → `{"ok": true, "service": "noobia-token-counter"}`
  - `GET /v1/usage` → UTC-day, UTC-hour, and UTC-minute totals by provider and by Noob
  - `POST /v1/check` → checks `daily_token_limit`, `hourly_token_limit`, `daily_request_limit`, `hourly_request_limit`, `minute_request_limit`
  - `POST /v1/record` → atomically increments all windows for `provider` and `noob`

**Offline resilience:** Every Noob sets `"token_counter": "Nexus:5057"` under
`services` in `noob.json`. When Nexus is reachable (1.5 s timeout), `agent.py`
and `worker.py` check and record against the shared Nexus server AND mirror to
their local `cloud_usage.json`. When Nexus is unreachable (e.g., Lynx outside on
LTE), they fall back transparently to their local `cloud_usage.json`.

## 4. `noob.json` Configuration Example

```json
{
  "services": {
    "brain": ["Nexus:8080/v1", "local:11434/v1"],
    "token_counter": "Nexus:5057",
    "cloud_brain": [
      {
        "name": "groq",
        "base_url": "https://api.groq.com/openai/v1",
        "model": "qwen/qwen3.8-27b",
        "key_path": "/etc/lynx/groq.key",
        "daily_request_limit": 95,
        "hourly_request_limit": 20,
        "hourly_token_limit": 250000,
        "daily_token_limit": 500000
      },
      {
        "name": "openrouter",
        "base_url": "https://openrouter.ai/api/v1",
        "model": "openrouter/free",
        "key_path": "/etc/lynx/openrouter.key",
        "daily_request_limit": 950,
        "minute_request_limit": 18
      },
      {
        "name": "openai",
        "base_url": "https://api.openai.com/v1",
        "model": "gpt-5.4-mini",
        "key_path": "/etc/lynx/openai.key",
        "daily_token_limit": 2400000
      },
      {
        "name": "deepseek",
        "base_url": "https://api.deepseek.com/v1",
        "model": "deepseek-flash",
        "key_path": "/etc/lynx/deepseek.key"
      }
    ]
  },
  "agent": {
    "allow_cloud_fallback": true,
    "worker": {
      "gpu_ticket_timeout_s": 25
    }
  }
}
```

## 5. Testing a Specific Provider Live

Only when `allow_cloud_fallback` is `true`, you can target a specific cloud
provider for a bounded verification turn with:

```sh
NOOBIA_CLOUD_PROVIDER=openrouter /usr/bin/python3 /usr/local/bin/lynx-agent --stdin
```
