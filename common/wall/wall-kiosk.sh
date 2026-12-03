#!/bin/sh
# Noobia wall kiosk: show a Noobia status page full screen on this machine's monitor.
# Universal: any Noob machine with a screen and Chromium (Argus's Pi first).
#
#   wall-kiosk.sh                  started at login by ~/.config/autostart/noobia-wall.desktop
#   touch ~/.config/noobia/wall-off   disable (takes effect at the next start; close the browser now with Alt+F4)
#
# It waits until Nexus answers, then opens the page in a kiosk Chromium with its own profile.
# The browser trusts only Nexus's web server key (NOOBIA_WALL_PIN, the SHA-256 of its public key),
# not every certificate. If Chromium closes or crashes it is started again after 5 s; nothing
# here ever restarts or powers off the machine (Principle 10).
URL=${NOOBIA_WALL_URL:-https://192.168.100.106:112/wall}
# Public key pin of argus/private/web_tls/server.crt (provision_certs.py). Recompute if it is re-provisioned:
#   openssl x509 -in server.crt -pubkey -noout | openssl pkey -pubin -outform der | openssl dgst -sha256 -binary | base64
PIN=${NOOBIA_WALL_PIN:-7Eem0vQfGYBYtbMckeE4yUAnbVKSoPfJa0k8GIShRB4=}
STATE=${XDG_STATE_HOME:-$HOME/.local/state}/noobia
PROFILE=$STATE/wall-chromium
OFF=${XDG_CONFIG_HOME:-$HOME/.config}/noobia/wall-off
BROWSER=$(command -v chromium || command -v chromium-browser)

[ -e "$OFF" ] && { echo "noobia-wall: disabled by $OFF"; exit 0; }
[ -n "$BROWSER" ] || { echo "noobia-wall: no Chromium on this machine" >&2; exit 1; }
# Wayland when the session has one (Raspberry Pi OS: labwc), else X11.
if [ -n "$WAYLAND_DISPLAY" ]; then PLATFORM=wayland; else PLATFORM=x11; fi
mkdir -p "$PROFILE"
exec >>"$STATE/wall-kiosk.log" 2>&1
while [ ! -e "$OFF" ]; do
    until curl -sk -m 5 -o /dev/null "$URL"; do sleep 10; done
    echo "$(date -Is) noobia-wall: opening $URL"
    "$BROWSER" --kiosk --noerrdialogs --disable-infobars --disable-session-crashed-bubble --no-first-run \
        --ozone-platform=$PLATFORM --password-store=basic --check-for-update-interval=31536000 --disable-features=Translate --disable-background-networking \
        --user-data-dir="$PROFILE" --ignore-certificate-errors-spki-list="$PIN" "$URL"
    echo "$(date -Is) noobia-wall: browser closed (exit $?); starting again in 5 s"
    sleep 5
done
