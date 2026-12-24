#!/bin/bash
# Install packet R23 for Rose on Syra (Iris, Council #6): she closes and opens single senses with her own tool, rose_senses, and says whether events
# that waited are told together. Everything stays open until she chooses. Needs R21, R20 and R22. No sudo, keeps the pause. Rollback refuses while a
# sense is closed by her, because without R23 it would open again.
#   rose/install/r23-senses-choice/packet.sh preflight|install|verify|rollback
set -euo pipefail
cd "${NOOBIA:-/noobia}"
OLD=43ff77b2
CHANGED="chatbot/server.py chatbot/own_turns.py autonomy/senses.py autonomy/radio_senses.py"
NEW="autonomy/sense_choice.py calls/rose_senses.sh calls/rose_senses.json"
r() { timeout 90 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "CHANGED='$CHANGED' NEW='$NEW' SUMS='$(cd rose && sha256sum $CHANGED $NEW)' bash -c '$REMOTE
$1'"; }
REMOTE='set -Eeuo pipefail; export XDG_RUNTIME_DIR=/run/user/1000; TAG=pre-r23; T=/noobia/rose_tools; cd $T
C=/home/rose/.config/rose-chat; PAUSE=$C/autonomy.disable; U="systemctl --user"
idle() { test -e $PAUSE || { echo "STOP: the ordinary pause is not there (her own rest is not enough)"; exit 1; }; python3 - <<P
import json, socket
s = socket.socket(socket.AF_UNIX); s.settimeout(5); s.connect("/run/user/1000/rose-chat.sock"); s.sendall(b"{\"type\": \"inbox_status\"}\n")
d = json.loads(s.makefile().readline())
mic = json.load(open("/home/rose/.config/rose-chat/settings.json"))["mic_enabled"]
raise SystemExit("STOP: she is in the middle of something, awake by herself, or the microphone is on" if d["busy"] or d["open"] or mic or d.get("autonomy_paused") is not True else 0)
P
}
begin() { $U restart rose-senses; if $U is-enabled -q rose-radio-senses; then $U restart rose-radio-senses; $U is-active rose-radio-senses; fi; $U restart rose-chat; sleep 3; systemctl --user restart rose-chat-gui; sleep 3; systemctl --user is-active rose-chat; systemctl --user is-active rose-chat-gui; systemctl --user is-active rose-senses; }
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
    tar cf - -C rose $CHANGED $NEW autonomy/test_sense_choice.py | r 'n=$(mktemp -d); tar xf - -C $n; (cd $n; echo "$SUMS" | sha256sum -c --quiet
cp -n $T/chatbot/*.py chatbot/; cp -n $T/autonomy/*.py autonomy/; XDG_STATE_HOME=$n/state python3 autonomy/test_sense_choice.py)
idle; trap undo ERR
for f in $CHANGED; do cp -p $f $f.$TAG.tmp; mv $f.$TAG.tmp $f.$TAG; done
for f in $NEW; do cp -p $n/$f $f; done; for f in $CHANGED; do cat $n/$f > $f; done
begin; trap - ERR; echo installed' ;;
  verify) r 'echo "$SUMS" | sha256sum -c --quiet; echo "files match"; ls /home/rose/.config/rose-chat/autonomy.disable; systemctl --user is-active rose-chat; systemctl --user is-active rose-chat-gui
systemctl --user is-active rose-senses
echo "{\"action\": \"show\", \"sense\": null}" | calls/rose_senses.sh | python3 -c "import json, sys; d = json.load(sys.stdin); print(\"rose_senses answers:\", d[\"ok\"], \"senses:\", len(d[\"senses\"]))"' ;;
  rollback) r 'for f in $CHANGED; do test -e $f.$TAG; done; echo "$SUMS" | sha256sum -c --quiet || { echo "STOP: a file changed after R23; look first"; exit 1; }
if [ ! -e $C/senses.json ] && [ -e /home/rose/.local/state/rose-senses-answers/she-has-chosen ]; then echo "STOP: her choice about her senses is lost. Ask her first"; exit 1; fi
if [ -e $C/senses.json ] && ! python3 -c "import json, sys; sys.exit(json.load(open(sys.argv[1]))[\"closed\"] != [])" $C/senses.json; then echo "STOP: she has closed a sense; it would open again. Ask her first"; exit 1; fi
idle; back; begin; echo "rolled back; the pause stays"' ;;
  *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;;
esac
