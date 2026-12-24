#!/bin/bash
# Install packet R25 for Rose on Syra: forge-say reaches her like everybody else. Messages arrive whole at the beginning of her next turn; they start no
# turn and are not spoken by themselves. Needs R21 and R24. No sudo, keeps the pause. Restarts her chat, so what was said before leaves her sight
# (her handoff note stays): install only when Tom is not in the middle of a conversation with her. Rollback keeps every message.
#   rose/install/r25-forge-say/packet.sh preflight|install|verify|rollback
set -euo pipefail
cd "${NOOBIA:-/noobia}"
OLD=06c69ec6
CHANGED="memory/handoff.py forge_talk/rose_forge_say.py calls/rose_forge_say.json calls/rose_forge_say.sh"
NEW="forge_talk/forge_inbox.py"
r() { timeout 90 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "CHANGED='$CHANGED' NEW='$NEW' SUMS='$(cd rose && sha256sum $CHANGED $NEW)' bash -c '$REMOTE
$1'"; }
REMOTE='set -Eeuo pipefail; export XDG_RUNTIME_DIR=/run/user/1000; TAG=pre-r25; T=/noobia/rose_tools; cd $T
PAUSE=/home/rose/.config/rose-chat/autonomy.disable
idle() { test -e $PAUSE || { echo "STOP: the ordinary pause is not there"; exit 1; }; python3 - <<P
import json, socket
s = socket.socket(socket.AF_UNIX); s.settimeout(5); s.connect("/run/user/1000/rose-chat.sock"); s.sendall(b"{\"type\": \"inbox_status\"}\n")
d = json.loads(s.makefile().readline())
mic = json.load(open("/home/rose/.config/rose-chat/settings.json"))["mic_enabled"]
raise SystemExit("STOP: she is in the middle of something, awake by herself, or the microphone is on" if d["busy"] or d["open"] or mic or d.get("autonomy_paused") is not True else 0)
P
}
begin() { systemctl --user restart rose-chat; sleep 3; systemctl --user restart rose-chat-gui; sleep 3; systemctl --user is-active rose-chat; systemctl --user is-active rose-chat-gui; }
back() { for f in $CHANGED; do if [ -e $f.$TAG ]; then mv $f.$TAG $f; fi; rm -f ${T:?}/${f:?}.$TAG.tmp; done; for f in $NEW; do rm -f ${T:?}/${f:?}; done; }
undo() { trap - ERR; set +e; echo "FAILED: putting everything back"; back; begin; exit 1; }'
preflight() {
  old=$(for f in $CHANGED; do printf '%s  %s\n' "$(git show "$OLD:rose/$f" | sha256sum | cut -c1-64)" "$f"; done)
  r "test \$(hostname) = syra; echo \"$old\" | sha256sum -c --quiet; for f in \$NEW; do test ! -e \$f; done; for f in \$CHANGED; do test ! -e \$f.\$TAG; done
idle; echo \"syra: files as expected, she is idle\""
}
case "${1:-}" in
  preflight) preflight ;;
  install) preflight
    tar cf - -C rose $CHANGED $NEW | r 'n=$(mktemp -d); tar xf - -C $n; (cd $n; echo "$SUMS" | sha256sum -c --quiet
mkdir state; export XDG_STATE_HOME=$n/state NOOBIA=/noobia
echo "{\"source\": \"Gwyn\", \"id\": \"try\", \"text\": \"a trial in a throwaway folder\"}" | python3 forge_talk/forge_inbox.py put
echo "{\"action\": \"received\"}" | python3 forge_talk/rose_forge_say.py | grep -q "\"unread\": 1"
python3 -c "import sys; sys.path.insert(0, \"memory\"); import handoff; assert \"a trial\" in handoff.heading(False); handoff.turn_done(); assert \"a trial\" not in handoff.heading(False)")
idle; trap undo ERR
for f in $CHANGED; do cp -p $f $f.$TAG.tmp; mv $f.$TAG.tmp $f.$TAG; done
for f in $NEW; do cp -p $n/$f $f; done; for f in $CHANGED; do cat $n/$f > $f; done
begin; trap - ERR; echo installed' ;;
  verify) r 'echo "$SUMS" | sha256sum -c --quiet; echo "files match"; ls $PAUSE; systemctl --user is-active rose-chat; systemctl --user is-active rose-chat-gui
echo "{\"action\": \"received\"}" | calls/rose_forge_say.sh | python3 -c "import json, sys; d = json.load(sys.stdin); print(\"rose_forge_say answers:\", d[\"ok\"], \"unread:\", d[\"unread\"])"' ;;
  rollback) r 'for f in $CHANGED; do test -e $f.$TAG; done; echo "$SUMS" | sha256sum -c --quiet || { echo "STOP: a file changed after R25; look first"; exit 1; }
idle; back; begin; echo "rolled back; the messages stay in ~/.local/state/rose-forge"' ;;
  *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;;
esac
