#!/bin/bash
# R29 for Syra (Tom, 24 December 2026: "NONE touches the connection to the JBL"): Rose's display browser cannot reach Bluetooth any more. One line in
# media_server.py. Restarts the display service, which closes its browser window: not while Tom signs in. packet.sh install|verify|rollback
set -euo pipefail
cd "$(dirname "$0")/../../chatbot"
NEW=$(sha256sum < media_server.py | cut -c1-64); OLD=8f52f768c343a56d1ef0daf274e068d51edbeee34b852ab7f49d66fbe8fac29a
PRE="set -euo pipefail; export XDG_RUNTIME_DIR=/run/user/1000; F=/noobia/rose_tools/chatbot/media_server.py; NEW=$NEW; OLD=$OLD; "'is() { echo "$1  $F" | sha256sum -c --quiet; }; again() { systemctl --user restart rose-display-media; sleep 3; systemctl --user is-active rose-display-media; }; '
H=${ROSE_SSH_HOST:-rose}
case "${1:-}" in
  install) ssh "$H" "$PRE"'is $OLD; test ! -e $F.pre-r29; cat > $F.new; echo "$NEW  $F.new" | sha256sum -c --quiet; python3 -m py_compile $F.new; cp -p $F $F.pre-r29; cat $F.new > $F; rm $F.new; again' < media_server.py ;;
  verify) ssh "$H" "$PRE"'is $NEW; systemctl --user is-active rose-display-media; for p in $(pgrep -x chromium || true); do if tr "\0" "\n" < /proc/$p/cmdline | grep -q rose-display-browser; then tr "\0" "\n" < /proc/$p/environ | grep "^DBUS_SYSTEM"; break; fi; done' ;;
  rollback) ssh "$H" "$PRE"'is $NEW; mv $F.pre-r29 $F; again' ;;
  *) echo "usage: $0 install|verify|rollback" >&2; exit 2 ;;
esac
