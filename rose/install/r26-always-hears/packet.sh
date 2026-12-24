#!/bin/bash
# Install packet R26 for Rose on Syra (Tom, 24 December 2026): she always hears while the microphone is on. Speech is parted only where the speaker
# pauses, never in a word; every piece is kept, without a limit, until "love" sends them all; a very long story is put in short by Ada, except its last
# two sentences. Her own voice is left out sentence by sentence. Needs R25 and the new transcription worker on Nexus (restart it first). No sudo, keeps
# the pause. Restarts her chat and her ears: only when Tom is not in a conversation with her.
#   rose/install/r26-always-hears/packet.sh preflight|install|verify|rollback
set -euo pipefail
cd "${NOOBIA:-/noobia}"
OLD=773104a9      # R25, with live.py from 7826cbbc
CHANGED="rose_tools/chatbot/server.py rose_tools/chatbot/core.py rose_tools/chatbot/inbox.py speech_to_text/live.py speech_to_text/decode_engine.py speech_to_text/nexus_client.py"
here() { sed "s#rose_tools/#rose/#g" <<< "$1"; }
sums() { for f in $CHANGED; do printf "%s  %s\n" "$(sha256sum < "$(here $f)" | cut -c1-64)" "$f"; done; }
r() { timeout 90 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "CHANGED='$CHANGED' SUMS='$(sums)' bash -c '$REMOTE
$1'"; }
REMOTE='set -Eeuo pipefail; export XDG_RUNTIME_DIR=/run/user/1000; TAG=pre-r26b; T=/noobia; cd $T
PAUSE=/home/rose/.config/rose-chat/autonomy.disable
idle() { test -e $PAUSE || { echo "STOP: the ordinary pause is not there"; exit 1; }; python3 - <<P
import json, socket
s = socket.socket(socket.AF_UNIX); s.settimeout(5); s.connect("/run/user/1000/rose-chat.sock"); s.sendall(b"{\"type\": \"inbox_status\"}\n")
d = json.loads(s.makefile().readline())
mic = json.load(open("/home/rose/.config/rose-chat/settings.json"))["mic_enabled"]
raise SystemExit("STOP: she is in the middle of something, awake by herself, or the microphone is on" if d["busy"] or d["open"] or mic or d.get("autonomy_paused") is not True else 0)
P
}
begin() { systemctl --user restart noobia-speech; systemctl --user is-active noobia-speech; systemctl --user restart rose-chat; sleep 3; systemctl --user restart rose-chat-gui; sleep 3; systemctl --user is-active rose-chat; systemctl --user is-active rose-chat-gui; }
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
cp -n $T/rose_tools/chatbot/*.py rose_tools/chatbot/; cp -n $T/speech_to_text/*.py speech_to_text/
(cd rose_tools/chatbot; $T/rose_tools/chatbot/.venv/bin/python -c "import server, core; assert core.last_sentences(\"One. Two. Three.\")[1] == \"Two. Three.\"")
(cd speech_to_text; $T/speech_to_text/.venv/bin/python -c "import live, numpy as np; q = np.zeros(8000, np.float32); assert list(live.phrases(iter([q] * 4), 2)) == []"))
idle; trap undo ERR
for f in $CHANGED; do cp -p $f $f.$TAG.tmp; mv $f.$TAG.tmp $f.$TAG; done
for f in $CHANGED; do cat $n/$f > $f; done
begin; trap - ERR; echo installed' ;;
  verify) r 'echo "$SUMS" | sha256sum -c --quiet; echo "files match"; ls $PAUSE; systemctl --user is-active rose-chat; systemctl --user is-active rose-chat-gui
systemctl --user is-active noobia-speech; test -S /run/user/1000/noobia-speech.sock; echo "her ears are ready; the microphone is off until Tom presses the button"' ;;
  rollback) r 'for f in $CHANGED; do test -e $f.$TAG; done; echo "$SUMS" | sha256sum -c --quiet || { echo "STOP: a file changed after R26; look first"; exit 1; }
idle; back; begin; echo "rolled back"' ;;
  *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;;
esac
