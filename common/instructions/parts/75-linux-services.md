## Nexus Linux services

Put Nexus Linux service entry scripts in `/noobia/common/services/` and systemd unit
source files in `/noobia/common/services/units/`. The latter directory's
`install_services.sh` installs all unit source files into
`/etc/systemd/system/` and reloads systemd. Run it with `--dry-run` to
inspect the installation first. Enabling, starting, stopping, or restarting a
unit is a separate, reviewed action. Keep unit `ExecStart` paths explicit and
point them at the shared service entry scripts. Use stdout and stderr or the
journal for bounded, inspectable output.

Existing service source paths are still live. Migrate each one only after
checking installed unit references, permissions, dependencies, recovery
paths, and a safe rollback. Do not bulk-move a running service merely to
match this layout.

**Keep the Nexus web page true.** The Nexus web service
([`common/nexus_web/`](/noobia/common/nexus_web/README.md),
`http://192.168.100.106:112/`) is Noobia's one window onto Nexus. It finds
running services, open ports, boots, and disks by itself; the rest needs you.
When you change any of these, update the page in the same piece of work:

- **A new web page or UI:** mount it in `nexus_web.py` under its own path
  (as `/aigel` and `/senses` are) and add a tile on the hub. Do not open a new
  TCP port for a page. A new port is only for a non-web API, and its unit
  description names it (`... (port N)`) so the ports table can label it.
- **A new or changed Noob, address, or probe port:** edit the one contact
  book, `common/CONTACT-BOOK.md`. A new local agent also needs its tmux
  session prefix in `presence.py` (`LOCAL_SESSIONS`).
- **A new caller of Ollama, or a new Dushich route:** teach
  `common/dushich/status.py` (`classify`) to name it, so the Ollama view and
  the Forge status line attribute it instead of showing `?`.
- **A new sensor, log, or diagnostic worth watching:** add it to
  `host_stats.py` or `ollama_stats.py` and the hub or `/ollama`.
- **A Noob gains a journal, notes database, or life story on a machine:** tell
  `noob_profile.py` where (`NEXUS_HOMES` for Noobs on Nexus, `REMOTE_MEMORY` for
  their own machines) so their page at `/noob/<name>` reads it live.
- **A retired service, port, or page:** remove its tile or link.

Run `python3 -m unittest discover -s common/nexus_web -p 'test_*.py'`, check
the page in a browser, and restart `nexus_web.service` after changing its code.

