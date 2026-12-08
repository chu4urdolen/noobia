# Files that existed only on Lynx

Copied from Lynx on 2026-12-08, when Tom asked whether all her tools are on GitHub. Paths are the paths on her. They are here so that
nothing is lost, not as install sources: check the live file before changing one.

- **Her own tools**, made with Dushich: `var/lib/noobia/tools/` (`lynx_thermo`, `read_alpine_env`, `read_uptime`).
- **No other source in the repository:** the five `etc/init.d/` services, `lynx-agentctl`, `lynx-agent-queue`, `lynx-display-pose-tool`,
  `lynx-kmsg-stream`, `lynx-modem-init.sh`, and `lynx-cellular-bringup.sh`. The last one is the old way to start the modem; the SIM PIN
  is taken out and must never be in Git.
- **Differ by a few lines from the repository's version:** `battery-watch.sh` and `thermal-cooling-watch.sh` (`lynx/linux-port/`),
  `lynx-agent-media` (`lynx/tools/lynx_agent_media.py`), and `lynx-rssi-service` (`lynx/tools/radio/`). Someone has to decide which
  version is right; until then, installing the repository's version would change how she behaves.

Not here: compiled programs (`lynx-portrait-display` is built from `lynx/tools/lynx_drm_dmabuf_pattern.c`), public libraries, her memory, her
state, and her keys.
