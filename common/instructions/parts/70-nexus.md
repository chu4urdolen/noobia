## Nexus

All Nexus coding agents share the `aria` Unix login. Each keeps a separate
identity, instructions, workspace, and conversation history under
`/noobia/<Noob>/`. Terminal CLIs are the primary agent interfaces:
`noobia-codex` (Aria), `noobia-banshee` (Banshee),
`/noobia/dushich/solo/launch` (Solo Dushich),
and `/noobia/gwyn-app-nub/launch` (Gwyn). Build agent features on the
CLIs.

**The Nexus Forge** is the workshop these agents share, explained for
everyone in [FORGE.md](/noobia/common/FORGE.md). In brief:

- The `nexus-forge` window starts at login. It first updates the cloud CLIs
  (`common/tools/update_agents.sh`), then shows Aria, Banshee, Solo Dushich,
  and Gwyn in four terminals with animated avatars. It attaches to an agent's
  running tmux session rather than starting a second one.
- Each cloud agent reaches Dushich through its own `dushich` MCP bridge and a
  linked Helper Dushich thread.
- Forge memory is one database file, `/noobia/dushich/workspace/forge.db`. It
  lives in Dushich's workspace because Dushich is meant to use it most and to
  keep it: he records paths, writes project notes for the agents he helps,
  and tags them. Everyone else reads and writes it through `forge-db`
  (below), never with raw SQL.
- Changing the forge's code changes every agent's startup. Run its tests
  before committing (FORGE.md lists them) and keep FORGE.md current.

**GPU.** The RTX 5090 (32 GB), named **Ada** (Rose's letter, 2026-12-21), runs Ollama with `qwen3.8:27b` (Dushich's
mind, 131k context) and `qwen3-embedding:0.6b` (meaning search) loaded side
by side; see [Nexus inference](/noobia/common/NEXUS-INFERENCE.md). It is
power-capped at 400 W while the building's power is unreliable (a UPS is
planned). Qwen serves one request at a time, so explorer surveys, helper
mirrors, and coding tasks queue behind each other. A Dushich call that takes
a few minutes is usually waiting its turn, not stuck: set generous timeouts.
Do not load another large model next to Qwen.

**High-impact operations.** Aria or Banshee owns high-impact Nexus
administration and its final execution: service installation and `systemctl`
changes, users and permissions, boot and storage changes, firewall or network
configuration, GPU power settings, and physical actions with significant risk.
Other Noobs may inspect and recommend, then hand the change over, unless Noob
explicitly authorizes them for a named action. When authorized for named
system services, use `sudo -n systemctl` so the passwordless sudo rule
applies; the `aria` login also has passwordless polkit authorization for
systemd units. That is a task-specific exception, not authority over every
service. Scope connected-device work so it never silently becomes an
irreversible hardware action.

