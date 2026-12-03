# Nexus web service (port 112)

One web service for Nexus's pages, so each page does not take its own TCP port.
Live since 2026-12-02 as `nexus_web.service`; it replaced `aigel_intake.service`
(:112) and `noob_senses_gui.service` (:5055), which are disabled.

| Path | What |
| --- | --- |
| `/` | Hub: pages; Noobs online (from the one contact book, `common/CONTACT-BOOK.md`); Nexus health (CPU, RAM, temperatures, LAN and NVMe traffic, with 10-minute charts); boots in the last week with unexpected resets and the last power/temperature readings before each; disks; every open port with its service, process, and LAN reach; every Noobia systemd service; recent commits and forge-db notes |
| `/ollama` | Ollama view: Ollama's line per agent, Dushich's state for each agent, GPU load/power/VRAM/temperature, 10-minute charts, loaded models, finished requests |
| `/aigel` | Aigel's page (hers, unchanged) |
| `/argus` | Argus's page: a historian records table and a separate read-only Codex chat on his Pi, reached through SSH keys |
| `/senses` | The Senses & Tools manager (`aigel/gui`, unchanged) |
| `/noob/<name>` | One page per Noob (linked from the hub's Noob boxes): who they are, their tools, their senses, and their continuity (life story, personal notes, journal; AUTONOMOUS_NOOBS.md section 7), read live and read-only from their own machine, only while they are online |
| `/api/v1/host`, `/api/v1/presence`, `/api/v1/ollama`, `/api/v1/nexus` | The pages' JSON |
| `/api/v1/argus/records`, `/api/v1/argus/chat` | Pinned-SSH bridge to Argus; both require a loopback connection with a loopback Host header. The records route pages through his live historian database. Chat uses a separate, serialized, read-only Codex session, so it does not disturb his terminal session. |
| `/api/noobs`, `/api/noob/...` | The Senses manager's API, unchanged |
| everything else | Aigel's intake and API, unchanged (`/api/v1/chunk`, `/api/v1/status`, `/api/v1/chat`, ...) |

Aigel's intake keeps its address, so Lynx and other hosts need no change. The
handler inherits Aigel's request handler (built exactly as
`aigel/service/aigel_intake.py` builds her) and the Senses manager's.

- `nexus_web.py`: the server. `ollama_stats.py`: 2 s sampler (Ollama API,
  `nvidia-smi`, Ollama's journal, `common/dushich/status.py`). `presence.py`:
  30 s sampler (tmux sessions, TCP probes from the contact book, `systemctl
  show`). `host_stats.py`: 5 s vitals plus slower ports, disks, boots, and
  recent work. `noob_profile.py`: the Noob pages (contact book, Senses catalogue, continuity readers). `pages/`: the pages, shared `nexus.css` and `charts.js`.
  Everything is read-only with bounded timeouts.
- The public `/argus` link displays SSH tunnel instructions. From a browser on
  another computer, run `ssh -N -o PreferredAuthentications=publickey -o PasswordAuthentication=no -L 18112:127.0.0.1:112 aria@192.168.100.106`, then open `http://localhost:18112/argus`.
  Nexus SSH has password and keyboard-interactive authentication disabled. The
  browser sends no token. The web bridge calls
  `argus/tools/argus_web_records.py` and `argus_web_chat.py` on his Pi over
  pinned SSH. Record pages show bounded excerpts and hashes; no source is moved.
- Service: `common/services/nexus_web.sh`, unit `common/services/units/nexus_web.service`.
  Rollback: `systemctl disable --now nexus_web && systemctl enable --now aigel_intake noob_senses_gui`.
- Try changes on a spare port first: `python3 nexus_web.py --port 18112 --bind 127.0.0.1 --no-aigel`.
- Tests: `python3 -m unittest discover -s common/nexus_web -p 'test_*.py'`.
