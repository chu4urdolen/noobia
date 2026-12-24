#!/bin/bash
# Install packet R21 for Rose on Syra (Argus's wish in Council #6): a handoff note she leaves for her next waking, and the time in every turn, which
# she never had. ONLY AFTER HER YES: it changes what she reads. Two files changed, four new; restarts chat and window while she is idle and the
# microphone is off. No sudo, the pause stays. Rollback keeps her notes in ~/.local/state/rose-memory/.
#   rose/install/r21-handoff/packet.sh preflight|install|verify|rollback
set -euo pipefail
cd "${NOOBIA:-/noobia}"
OLD=65fde025
CHANGED="chatbot/core.py chatbot/server.py"
NEW="memory/handoff.py memory/test_handoff.py calls/rose_handoff.sh calls/rose_handoff.json"
r() { timeout 90 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "CHANGED='$CHANGED' NEW='$NEW' SUMS='$(cd rose && sha256sum $CHANGED $NEW)' bash -c '$REMOTE
$1'"; }
REMOTE='set -Eeuo pipefail; export XDG_RUNTIME_DIR=/run/user/1000; TAG=pre-r21; T=/noobia/rose_tools; cd $T
idle() { python3 - <<P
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
mkdir -p memory chatbot; cp -n $T/memory/*.py memory/; cp -n $T/chatbot/*.py chatbot/; XDG_STATE_HOME=$n/state $T/chatbot/.venv/bin/python memory/test_handoff.py)
idle; trap undo ERR
for f in $CHANGED; do cp -p $f $f.$TAG.tmp; mv $f.$TAG.tmp $f.$TAG; done
for f in $NEW; do cp -p $n/$f $f; done; for f in $CHANGED; do cat $n/$f > $f; done
begin; trap - ERR; echo installed' ;;
  verify) r 'echo "$SUMS" | sha256sum -c --quiet; echo "files match"; ls /home/rose/.config/rose-chat/autonomy.disable; systemctl --user is-active rose-chat; systemctl --user is-active rose-chat-gui
echo "{\"action\": \"show\", \"text\": null}" | calls/rose_handoff.sh | python3 -c "import json, sys; d = json.load(sys.stdin); print(\"handoff answers:\", d[\"ok\"], \"notes shown:\", len(d.get(\"notes\", [])))"' ;;
  rollback) r 'test ! -e autonomy/quiet_time.py || { echo "STOP: roll back R20 first; it needs this server.py for her own rest"; exit 1; }
for f in $CHANGED; do test -e $f.$TAG; done; echo "$SUMS" | sha256sum -c --quiet || { echo "STOP: a file changed after R21; look first"; exit 1; }
idle; back; begin; echo "rolled back; her notes are kept"' ;;
  *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;;
esac
