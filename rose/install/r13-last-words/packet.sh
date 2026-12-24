#!/bin/sh
# Install packet R13 for Rose on Syra: "stop" closes the microphone at once, and what was already said is still understood (Tom, 2026-12-24: his
# words were lost twice). Also: the hardware line no longer stays at "checking". Five files; restarts her hearing, chat and window, only while
# she is idle and the microphone is off. No sudo. The pause stays as it is.
#   rose/install/r13-last-words/packet.sh preflight|install|verify|rollback
set -eu
NOOBIA=${NOOBIA:-/noobia}
D=/noobia
FILES="rose_tools/chatbot/server.py rose_tools/chatbot/dashboard.py speech_to_text/live.py speech_to_text/speech_service.py speech_to_text/capture_supervisor.py"
here() { echo "$1" | sed "s#^rose_tools/#rose/#"; }
TAG=pre-r13
r() { timeout 60 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "$@"; }
sums() { for f in $FILES; do printf '%s  %s\n' "$(sha256sum < "$NOOBIA/$(here $f)" | cut -c1-64)" "$f"; done; }
old() { for f in $FILES; do printf '%s  %s\n' "$(git -C "$NOOBIA" show "1a3a2d1b:$(here $f)" | sha256sum | cut -c1-64)" "$f"; done; }
IDLE='python3 -c "
import json, socket
s = socket.socket(socket.AF_UNIX); s.settimeout(5); s.connect(\"/run/user/1000/rose-chat.sock\"); s.sendall(b\"{\\\"type\\\": \\\"inbox_status\\\"}\n\")
d = json.loads(s.makefile().readline())
raise SystemExit(\"STOP: she is in the middle of something\" if d[\"busy\"] or d[\"open\"] or json.load(open(\"/home/rose/.config/rose-chat/settings.json\"))[\"mic_enabled\"] else 0)"'

preflight() { r "set -eu; test \$(hostname) = syra; cd $D; echo '$(old)' | sha256sum -c --quiet; for f in $FILES; do test ! -e \$f.$TAG; done; $IDLE; echo 'syra: files as expected, she is idle'"; }
restart() { r "$IDLE && systemctl --user restart noobia-speech rose-chat && sleep 2 && systemctl --user restart rose-chat-gui && sleep 4 && systemctl --user is-active noobia-speech rose-chat rose-chat-gui"; }
install_() {
  preflight
  t=$(mktemp -d); for f in $FILES; do mkdir -p "$t/$(dirname $f)"; cp "$NOOBIA/$(here $f)" "$t/$f"; done
  tar cf - -C "$t" $FILES | r "set -eu; cd $D; n=\$(mktemp -d); tar xf - -C \$n; echo '$(sums)' > \$n/S; (cd \$n; sha256sum -c --quiet S; python3 -m py_compile $FILES)
     for f in $FILES; do cp -p \$f \$f.$TAG; cat \$n/\$f > \$f; done; rm -r \$n"
  rm -r "$t"
  restart
}
verify() { r "set -eu; cd $D; echo '$(sums)' | sha256sum -c --quiet; echo 'files match'; ls /home/rose/.config/rose-chat/autonomy.disable; systemctl --user is-active noobia-speech rose-chat rose-chat-gui
     python3 -c 'import json; print(\"microphone on:\", json.load(open(\"/home/rose/.config/rose-chat/settings.json\"))[\"mic_enabled\"])'"; }
rollback() { r "set -eu; cd $D; for f in $FILES; do mv \$f.$TAG \$f; done"; restart; }
case "${1:-}" in preflight|verify|rollback) "$1" ;; install) install_ ;; *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;; esac
