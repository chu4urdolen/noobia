#!/bin/sh
# Install packet R12 for Rose on Syra: the microphone button and the line below it always say whether she is listening (Tom, 2026-12-24: it
# looked stuck). Two files; restarts rose-chat and its window, only while she is not in a turn. No sudo. Microphone and pause stay as they are.
#   rose/install/r12-microphone-button/packet.sh preflight|install|verify|rollback
set -eu
NOOBIA=${NOOBIA:-/noobia}
D=/noobia/rose_tools/chatbot
TAG=pre-r12
r() { timeout 60 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "$@"; }
sums() { (cd "$NOOBIA/rose/chatbot" && sha256sum server.py dashboard.py); }
old() { for f in server.py dashboard.py; do printf '%s  %s\n' "$(git -C "$NOOBIA" show "b27a6139:rose/chatbot/$f" | sha256sum | cut -c1-64)" "$f"; done; }
IDLE='python3 -c "
import json, socket
s = socket.socket(socket.AF_UNIX); s.settimeout(5); s.connect(\"/run/user/1000/rose-chat.sock\"); s.sendall(b\"{\\\"type\\\": \\\"inbox_status\\\"}\n\")
d = json.loads(s.makefile().readline())
raise SystemExit(\"STOP: she is in the middle of something\" if d[\"busy\"] or d[\"open\"] else 0)"'

preflight() { r "set -eu; test \$(hostname) = syra; cd $D; echo '$(old)' | sha256sum -c --quiet; test ! -e server.py.$TAG; $IDLE; echo 'syra: files as expected, she is idle'"; }
restart() { r "$IDLE && systemctl --user restart rose-chat rose-chat-gui && sleep 4 && systemctl --user is-active rose-chat rose-chat-gui"; }
install_() {
  preflight
  (cd "$NOOBIA/rose/chatbot" && tar cf - server.py dashboard.py) | r "set -eu; cd $D; mkdir r12.new; tar xf - -C r12.new; cp -p server.py server.py.$TAG
     cp -p dashboard.py dashboard.py.$TAG; .venv/bin/python -m py_compile r12.new/*.py; mv r12.new/*.py .; rm -r r12.new"
  restart
}
verify() { r "set -eu; cd $D; echo '$(sums)' | sha256sum -c --quiet; echo 'files match'; ls /home/rose/.config/rose-chat/autonomy.disable; systemctl --user is-active rose-chat rose-chat-gui
     python3 -c 'import json; print(\"microphone on:\", json.load(open(\"/home/rose/.config/rose-chat/settings.json\"))[\"mic_enabled\"])'"; }
rollback() { r "set -eu; cd $D; mv server.py.$TAG server.py; mv dashboard.py.$TAG dashboard.py"; restart; }
case "${1:-}" in preflight|verify|rollback) "$1" ;; install) install_ ;; *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;; esac
