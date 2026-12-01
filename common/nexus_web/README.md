# Nexus web service (port 112)

One web service for Nexus's pages, so each page does not take its own TCP port.

| Path | What |
| --- | --- |
| `/` | Hub: links to every page; which Noobs are online (from the one contact book, `common/CONTACT-BOOK.md`); every running Noobia systemd service with its ports |
| `/ollama` | Ollama view: Ollama's line per agent, Dushich's state for each agent, GPU load/power/VRAM/temperature, 10-minute charts, loaded models, finished requests |
| `/aigel` | Aigel's page (hers, unchanged) |
| `/api/v1/ollama`, `/api/v1/presence`, `/api/v1/nexus` | The pages' JSON |
| everything else | Aigel's intake and API, unchanged (`/api/v1/chunk`, `/api/v1/status`, `/api/v1/chat`, ...) |

Aigel's intake keeps its address, so Lynx and other hosts need no change. The
service builds Aigel exactly as `aigel/service/aigel_intake.py` does and
subclasses her request handler.

- `nexus_web.py`: the server. `ollama_stats.py`: a 2 s sampler (Ollama API,
  `nvidia-smi`, Ollama's journal, `common/dushich/status.py`). `presence.py`:
  a 30 s sampler (tmux sessions, TCP probes from the contact book,
  `systemctl show`). Everything is read-only with bounded timeouts.
- Service: `common/services/nexus_web.sh`, unit source
  `common/services/units/nexus_web.service` (replaces `aigel_intake.service`
  on the same port).
- Try it on a spare port: `python3 nexus_web.py --port 18112 --no-aigel`.
- Tests: `python3 -m unittest discover -s common/nexus_web -p 'test_*.py'`.
