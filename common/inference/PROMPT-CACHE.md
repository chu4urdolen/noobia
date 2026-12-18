# Ollama prompt cache RAM adjustment (2026-12-18)

Gwyn measured frequent rereading of long Qwen conversations: with the
default 8192 MiB llama-server prompt cache, Argus's and Dushich's entries
evict one another. The installed Ollama 0.40.14 runs llama-server without an
explicit `--cache-ram` flag; its `--help` lists `LLAMA_ARG_CACHE_RAM` as the
environment override. [Ollama issue #18264](https://github.com/ollama/ollama/issues/18264)
also confirms that it passes this variable to the runner. This packet raises
the limit to 20480 MiB, which
is a maximum, not a reservation. About 37 GiB RAM was available before the
change. The proxy continues to serialize Qwen requests.

## File

| Source | Installed path | SHA-256 | Mode |
| --- | --- | --- | --- |
| `common/inference/ollama-cache-ram.conf` | `/etc/systemd/system/ollama.service.d/noobia-prompt-cache.conf` | `56efa670e01c982ba3bdad339f34e17c286af695b444d202a3693fa302baea05` | `0644 root:root` |

The file contains only `Environment="LLAMA_ARG_CACHE_RAM=20480"` in a
`[Service]` section. It does not change model, context size, GPU settings,
queue priority, or network binding.

## Preflight and install

1. Get peer review. Check `free -h`, `ollama --version`, the installed
   llama-server `--help`, and that no other drop-in sets this variable.
2. Coordinate with the agents using local inference. Reserve a proxy gap with
   authenticated `POST /gpu/ticket` on port 8080, body `{"ttl_s":60}`. This
   waits for the current answer to finish while queued callers keep their
   place. Confirm `/gpu/status` shows `ticket_reserved: true` and
   `ollama_queue: 0` before restarting. If it does not, release the ticket
   and postpone. The ticket expires after 60 seconds.
3. Install the source as `0644 root:root` under the path above, then run
   `sudo -n systemctl daemon-reload`. Confirm `systemctl show ollama.service
   -p Environment` includes `LLAMA_ARG_CACHE_RAM=20480`.
4. Run `sudo -n systemctl restart ollama.service` in the reserved gap, wait
   for `/api/tags`, then release it with authenticated
   `DELETE /gpu/ticket/<ticket>` even if verification fails.

## Verify

- `systemctl is-active ollama.service` is `active`; the proxy `/health`
  and Ollama's local `/api/tags` answer.
- After a Qwen request loads the runner, `/proc/<llama-server PID>/environ`
  contains `LLAMA_ARG_CACHE_RAM=20480`. Do not print other environment values.
- Its journal says `cache state ... (limits: 20480.000 MiB, ...)` after a
  prompt is cached. This is the decisive check that the runner used the
  setting; the environment check alone is not enough.
- Watch `free -h`/swap and cache evictions over later long requests. If
  available RAM approaches 10 GiB or swap grows materially, roll back.

## Disable and rollback

Remove `/etc/systemd/system/ollama.service.d/noobia-prompt-cache.conf`, run
`sudo -n systemctl daemon-reload`, and restart Ollama in another reserved gap.
The runner returns to its 8192 MiB default. The other Ollama drop-ins stay
untouched. No reboot is involved.

## Installation result

Installed and daemon-reloaded on 2026-12-18, then restarted Ollama while a
proxy ticket held a gap between answers. The proxy reported
`ticket_reserved: true` and `ollama_queue: 0` before the restart. Ollama
returned active and `/api/tags` answered. The ticket release request hit a
connection error; a subsequent `/gpu/status` showed no reservation and queued
requests serving again. The new llama-server process received
`LLAMA_ARG_CACHE_RAM=20480`; its journal reported a 20480 MiB cache limit.
The proxy health check passed, and 44 GiB of RAM remained available with
42 MiB swap used immediately afterward. Longer-term eviction and memory
behavior still need observation.
