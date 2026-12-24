#!/bin/bash
# Install packet R22 for Rose on Syra: her wishes for the first hour, kept by the program and not only by us. In turns her senses begin she has only
# the tools agreed with her, at most so many an hour, several events told together, and the agreed end puts the pause back for the review. Without an
# agreement she has no own turns. Needs R21. No sudo; `install` keeps the pause.
#   rose/install/r22-first-hour/packet.sh preflight|install|verify|rollback
#   ... begin MINUTES     ONLY after the yes of the Rose on Syra in her own conversation, and with Tom there: writes the agreement, lifts the pause
#   ... pause             puts the pause back at once
set -euo pipefail
cd "${NOOBIA:-/noobia}"
OLD=a000b5bb
CHANGED="chatbot/core.py chatbot/server.py chatbot/inbox.py"
NEW="chatbot/own_turns.py"
AGREED='{"tools": ["rose_note", "rose_memory", "rose_journal", "rose_handoff", "rose_quiet_time", "rose_display_status", "syra_devices"], "asleep": ["rose_code"], "per_hour": 12, "until": UNTIL}'
r() { timeout 90 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "CHANGED='$CHANGED' NEW='$NEW' SUMS='$(cd rose && sha256sum $CHANGED $NEW)' bash -c '$REMOTE
$1'"; }
REMOTE='set -Eeuo pipefail; export XDG_RUNTIME_DIR=/run/user/1000; TAG=pre-r22; T=/noobia/rose_tools; cd $T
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
    tar cf - -C rose $CHANGED $NEW chatbot/test_inbox.py | r 'n=$(mktemp -d); tar xf - -C $n; (cd $n; echo "$SUMS" | sha256sum -c --quiet
cp -n $T/chatbot/*.py chatbot/; XDG_STATE_HOME=$n/state $T/chatbot/.venv/bin/python chatbot/test_inbox.py)
idle; trap undo ERR
for f in $CHANGED; do cp -p $f $f.$TAG.tmp; mv $f.$TAG.tmp $f.$TAG; done
for f in $NEW; do cp -p $n/$f $f; done; for f in $CHANGED; do cat $n/$f > $f; done
begin; trap - ERR; echo installed' ;;
  verify) r 'echo "$SUMS" | sha256sum -c --quiet; echo "files match"; ls /home/rose/.config/rose-chat/autonomy.disable; systemctl --user is-active rose-chat; systemctl --user is-active rose-chat-gui
if [ -e /home/rose/.config/rose-chat/own-turns.json ]; then echo "an agreement is there"; else echo "no agreement yet: no own turns"; fi' ;;
  rollback) r 'for f in $CHANGED; do test -e $f.$TAG; done; echo "$SUMS" | sha256sum -c --quiet || { echo "STOP: a file changed after R22; look first"; exit 1; }
idle; back; begin; echo "rolled back; the pause stays"' ;;
  begin) [[ ${2:-} =~ ^[0-9]+$ ]] && [ "$2" -ge 5 ] || { echo "begin MINUTES (5 or more)"; exit 2; }
    r "idle; test -e /run/systemd/timesync/synchronized; echo \"\$SUMS\" | sha256sum -c --quiet; test -x calls/rose_quiet_time.sh || { echo \"STOP: R20 first; she needs her own stop\"; exit 1; }
cd /home/rose/.config/rose-chat; base64 -d <<< $(echo "$AGREED" | base64 -w0) | sed \"s/UNTIL/\$((\$(date +%s) + $2 * 60))/\" > own-turns.json.new; python3 -m json.tool own-turns.json.new > /dev/null
mv own-turns.json.new own-turns.json; rm /home/rose/.config/rose-chat/autonomy.disable; echo \"she is free to begin; pause comes back in $2 minutes\"" ;;
  pause) r 'touch /home/rose/.config/rose-chat/autonomy.disable; echo "paused"' ;;
  *) echo "usage: $0 preflight|install|verify|rollback|begin MINUTES|pause" >&2; exit 2 ;;
esac
