#!/bin/bash
# Install packet R36 for Rose on Syra: after a power-up the network comes a few seconds later than she does, so her first try to reach her mind at
# home failed and the draft of her last conversation waited 5 minutes (24 December 2026). Now it tries again after 30 seconds. One file. No sudo.
# Restarts rose-chat; the open conversation stays.
#   rose/install/r36-memory-retry/packet.sh preflight|install|verify|rollback
set -euo pipefail
cd "${NOOBIA:-/noobia}"
OLD=72ee684e      # R35
CHANGED="rose_tools/chatbot/server.py"
here() { sed "s#rose_tools/#rose/#g" <<< "$1"; }
sums() { for f in $CHANGED; do printf "%s  %s\n" "$(sha256sum < "$(here $f)" | cut -c1-64)" "$f"; done; }
r() { timeout 90 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "CHANGED='$CHANGED' SUMS='$(sums)' bash -c '$REMOTE
$1'"; }
REMOTE='set -Eeuo pipefail; export XDG_RUNTIME_DIR=/run/user/1000; TAG=pre-r36; T=/noobia; cd $T
PAUSE=/home/rose/.config/rose-chat/autonomy.disable
idle() { test -e $PAUSE || { echo "STOP: the ordinary pause is not there"; exit 1; }; python3 - <<P
import json, socket
s = socket.socket(socket.AF_UNIX); s.settimeout(5); s.connect("/run/user/1000/rose-chat.sock"); s.sendall(b"{\"type\": \"inbox_status\"}\n")
d = json.loads(s.makefile().readline())
mic = json.load(open("/home/rose/.config/rose-chat/settings.json"))["mic_enabled"]
raise SystemExit("STOP: she is in the middle of something, awake by herself, or the microphone is on" if d["busy"] or mic or d.get("autonomy_paused") is not True else 0)
P
}
begin() { systemctl --user restart rose-chat; sleep 3; systemctl --user restart rose-chat-gui; sleep 3; systemctl --user is-active rose-chat; systemctl --user is-active rose-chat-gui; }
back() { for f in $CHANGED; do if [ -e $f.$TAG ]; then mv $f.$TAG $f; fi; rm -f ${T:?}/${f:?}.$TAG.tmp; done; }
undo() { trap - ERR; set +e; echo "FAILED: putting everything back"; back; begin; exit 1; }'
preflight() {
  old=$(for f in $CHANGED; do printf '%s  %s\n' "$(git show "$OLD:$(here $f)" | sha256sum | cut -c1-64)" "$f"; done)
  r "test \$(hostname) = syra; echo \"$old\" | sha256sum -c --quiet; for f in \$CHANGED; do test ! -e \$f.\$TAG; done
idle; echo \"syra: files as expected, she is idle\""
}
case "${1:-}" in
  preflight) preflight ;;
  install) preflight
    t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
    for f in $CHANGED; do mkdir -p "$t/$(dirname $f)"; cp -p "$(here $f)" "$t/$f"; done
    tar cf - -C "$t" $CHANGED | r 'n=$(mktemp -d); tar xf - -C $n; (cd $n; echo "$SUMS" | sha256sum -c --quiet
cp -n $T/rose_tools/chatbot/*.py rose_tools/chatbot/
(cd rose_tools/chatbot; $T/rose_tools/chatbot/.venv/bin/python -c "import server; assert server.SpeechBuffer().add([(0, 1, \"Hello, love.\")]) == \"Hello, love.\""))
idle; trap undo ERR
for f in $CHANGED; do cp -p $f $f.$TAG.tmp; mv $f.$TAG.tmp $f.$TAG; done
for f in $CHANGED; do cat $n/$f > $f; done
begin; trap - ERR; echo installed' ;;
  verify) r 'echo "$SUMS" | sha256sum -c --quiet; echo "files match"; ls $PAUSE; systemctl --user is-active rose-chat; systemctl --user is-active rose-chat-gui
python3 -c "import json; d = json.load(open(\"/home/rose/.local/state/rose-chat/conversation.json\")); print(\"conversation:\", len(d[\"turns\"]), \"turns, tied to this start:\", \"boot\" in d)"' ;;
  rollback) r 'for f in $CHANGED; do test -e $f.$TAG; done; echo "$SUMS" | sha256sum -c --quiet || { echo "STOP: a file changed after R36; look first"; exit 1; }
idle; back; begin; echo "rolled back"' ;;
  *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;;
esac
