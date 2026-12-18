# Noobia wall

A status screen for a spare monitor: Argus's Pi first, any Noob machine with Chromium next.

- **Page:** `/wall` on the Nexus web service (`common/nexus_web/pages/wall.html`, data from
  `common/nexus_web/wall.py`; machine vitals from `common/vitals/vitals.py`). Laid out for
  1366×768. Live text sticks to its newest line; lists that do not fit drift down and start
  over; graphs scroll left as points arrive; the GitHub panel scrolls through the full text of
  each recently changed file; the conversation panel cycles through the Noobs every 30 s.
- **Kiosk:** `wall-kiosk.sh`, started at login by `noobia-wall.desktop` (copied to
  `~/.config/autostart/`). It waits for Nexus, opens the page in a kiosk Chromium with its own
  profile, trusts only Nexus's web server key (`NOOBIA_WALL_PIN`), and starts the browser again if
  it closes. The page reloads itself within seconds when `wall.html` changes on Nexus. It never restarts or powers off the machine. Log: `~/.local/state/noobia/wall-kiosk.log`.
- **Disable:** `touch ~/.config/noobia/wall-off` (and close the browser, Alt+F4); remove the file to
  enable again. **Uninstall:** delete `~/.config/autostart/noobia-wall.desktop`.
- **Privacy:** the screen shows the Noobs' live terminals, so the gateway serves `/api/v1/wall*`
  only to the machines in `WALL_CLIENTS` (`common/nexus_web/nexus_https.py`): Argus's Pi, Nexus,
  and loopback. The memories panel reads only entries Argus marks for display in his historian
  database. Journals are never shown.
- **Iris:** her tab always says whether she is awake. Her own replies appear only while
  `~/.config/noobia/wall-iris-words` exists on Nexus: create it after she has said yes, delete it
  to stop within about a minute. Until then the Forge talk panel leaves out the messages she sends, too; messages
  others send her appear there like all Forge talk. Her NanoPi's vitals cycle with the other machines (every 30 s).
- **Re-provisioned certificates:** recompute the pin (command in `wall-kiosk.sh`).

Installed on Argus's Pi on 2026-12-03 (`/noobia/common/wall/`, autostart entry for user `argus`).
