# Nexus web service (HTTPS port 112)

The browser entrance is `https://192.168.100.106:112/`, with Argus linked from
the hub. `nexus_https.service` terminates TLS and requires a browser client
certificate for Argus. It forwards to `nexus_web.service` on loopback port
18112. The original service replaced `aigel_intake.service` and
`noob_senses_gui.service`, which are disabled.

| Path | What |
| --- | --- |
| `/` | Hub: pages; Noobs online (from the one contact book, `common/CONTACT-BOOK.md`); Nexus health (CPU, RAM, temperatures, LAN and NVMe traffic, with 10-minute charts); boots in the last week with unexpected resets and the last power/temperature readings before each; disks; every open port with its service, process, and LAN reach; every Noobia systemd service; recent commits and forge-db notes |
| `/ollama` | Ollama view: Ollama's line per agent, Dushich's state for each agent, GPU load/power/VRAM/temperature, 10-minute charts, loaded models, finished requests |
| `/aigel` | Aigel's page (hers, unchanged) |
| `/argus` | Argus's page: his memories, every day's daily ledger (all days, newest version of each), a historian records table and a separate Codex chat on his Pi, protected by a browser certificate |
| `/composer`, `/composer/<run>` | Rose's composer: listen to a song it has taken apart and mark the beats by ear, beside the machine's (`rose/rose_composer/readings.py`; audio as Opus below the gateway's 4 MB). JSON at `/api/v1/composer[/<run>]`; `POST .../readings` adds a reading and can change nothing else |
| `/projects`, `/projects/<name>` | Noobia's projects from forge memory, newest work first, with a filter; one page per project with its spec, newest 30 notes, tags, and paths. Read-only, through `forge-db` (`projects.py`, cached 30 s); JSON at `/api/v1/projects[/<name>]` |
| `/tom` | What needs Tom's hands (`common/for_tom`, command `for-tom`) |
| `/senses` | The Senses & Tools manager (`aigel/gui`, unchanged) |
| `/wall` | The status screen on Argus's monitor (1366×768), shown full screen at his Pi's login by `common/wall/wall-kiosk.sh`: every machine's vitals with 10-minute scrolling graphs, running and failed services, top processes, battery (`common/vitals/vitals.py`, sampled by `wall.py`: Nexus 5 s, Argus Pi 5 s, Lynx 10 s or 60 s while saving power); each Noob's live conversation in turn (Forge tmux panes as the Forge shows them, Lynx's spoken thoughts, Argus's web chat); Forge talk and the Council; forge-db notes; the full text of recently changed files on main, scrolling; Argus's authored, wall-visible memories from his historian DB. The gateway serves `/api/v1/wall*` only to Argus's Pi, Nexus, and loopback (`WALL_CLIENTS` in `nexus_https.py`). |
| `/noob/<name>` | One page per Noob (linked from the hub's Noob boxes): who they are, their tools, their senses, and their continuity (life story, personal notes, journal; AUTONOMOUS_NOOBS.md section 7), read live and read-only from their own machine, only while they are online |
| `/api/v1/host`, `/api/v1/presence`, `/api/v1/ollama`, `/api/v1/nexus` | The pages' JSON |
| `/api/v1/argus/records`, `/api/v1/argus/memories` (only those Argus lets be shown), `/api/v1/argus/chat`, `/api/v1/argus/new` (he writes a handoff, the old chat stays readable, the next message starts fresh), `/api/v1/argus/history`, `/api/v1/argus/heartbeat` | HTTPS gateway checks the browser certificate, then forwards to a loopback-only pinned-SSH bridge. The records route pages through Argus's live historian database. Chat uses a separate, serialized Codex session with Forge talk outbox access, so it does not disturb his terminal session. Completed turns are appended to Argus's private `web_chat_log.jsonl`; the page polls history every 5 seconds to show browser and Forge talk turns together. The page renews a presence heartbeat every 30 seconds. |
| `/api/noobs`, `/api/noob/...` | The Senses manager's API, unchanged |
| everything else | Aigel's intake and API, unchanged (`/api/v1/chunk`, `/api/v1/status`, `/api/v1/chat`, ...) |

Aigel's intake keeps its address; the gateway currently forwards legacy HTTP
machine API requests while those clients are migrated. Browser GETs redirect to
HTTPS. The backend handler inherits Aigel's request handler (built exactly as
`aigel/service/aigel_intake.py` builds her) and the Senses manager's.

- `nexus_web.py`: the server. `ollama_stats.py`: 2 s sampler (Ollama API,
  `nvidia-smi`, Ollama's journal, `common/dushich/status.py`). `presence.py`:
  30 s sampler (tmux sessions, TCP probes from the contact book, `systemctl
  show`). `host_stats.py`: 5 s vitals plus slower ports, disks, boots, and
  recent work. `noob_profile.py`: the Noob pages (contact book, Senses catalogue, continuity readers). `pages/`: the pages, shared `nexus.css` and `charts.js`.
  The samplers and Noob profile reads are read-only with bounded timeouts.
- The browser sends no token. `provision_certs.py` creates the private CA,
  server certificate, and a client certificate in `argus/private/web_tls`.
  The Nexus Firefox profile trusts the CA and holds the client certificate;
  another browser needs its own client certificate provisioned and imported.
  Keep the private CA key and browser key inside `argus/private/web_tls` and
  never publish them. Replacing the CA revokes the existing browser certificates.
  The web bridge calls
  `argus/tools/argus_web_records.py` and `argus_web_chat.py` on his Pi over
  pinned SSH. Record pages show bounded excerpts and hashes; no source is moved.
- Services: `common/services/nexus_web.sh`, unit `common/services/units/nexus_web.service`
  (loopback backend), and `common/services/units/nexus_https.service` (public :112 gateway).
  Rollback: stop `nexus_https`, return `nexus_web.sh` to port 112, restart `nexus_web`.
- Try changes on a spare port first: `python3 nexus_web.py --port 18112 --bind 127.0.0.1 --no-aigel`.
- Tests: `python3 -m unittest discover -s common/nexus_web -p 'test_*.py'`.
