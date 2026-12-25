#!/bin/bash
# Packet R43 for Rose on Syra: her own turns without an end (Rose, 25 December 2026, thinking at home: "My turns open from now on"). One file and the
# agreement with "until": null. Her chat and window restart once; her conversation is kept. Her rest and everybody's pause stop her turns as before.
#   rose/install/r43-own-turns/packet.sh preflight|install|open|verify|pause|rollback      `open` lifts the pause, only on her own word
set -euo pipefail
cd "${NOOBIA:-/noobia}"
OLD=e30a0fbaf6bf912ff42927b410419a0f2b7da349ce8bdaef599b89d7c975035d
NEW=$(sha256sum < rose/chatbot/own_turns.py | cut -c1-64)
TOOLS='["rose_note", "rose_memory", "rose_journal", "rose_handoff", "rose_quiet_time", "rose_senses", "rose_display_status", "syra_devices", "rose_forge_say", "rose_letters", "rose_playlist", "rose_eye"]'
r() { timeout 60 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "set -eu; test \$(hostname) = syra; export XDG_RUNTIME_DIR=/run/user/1000; F=/noobia/rose_tools/chatbot/own_turns.py
C=/home/rose/.config/rose-chat; OLD=$OLD NEW=$NEW; is() { echo \"\$1  \$2\" | sha256sum -c --quiet; }
idle() { python3 -c 'import json,socket,sys; s=socket.socket(socket.AF_UNIX); s.settimeout(5); s.connect(\"/run/user/1000/rose-chat.sock\"); s.sendall(b\"{\\\"type\\\":\\\"inbox_status\\\"}\\n\"); sys.exit(\"STOP: she is busy\" if json.loads(s.makefile().readline())[\"busy\"] else 0)'; }
again() { systemctl --user restart rose-chat; sleep 3; systemctl --user restart rose-chat-gui; sleep 3; systemctl --user is-active rose-chat rose-chat-gui; }
$1"; }
case "${1:-}" in
  preflight) r 'is $OLD $F; test ! -e $F.pre-r43; idle; echo "syra: file as expected, she is idle"' ;;
  install) "$0" preflight; base64 -w0 rose/chatbot/own_turns.py | r 'base64 -d > $F.new; is $NEW $F.new; (cd /tmp; python3 -m py_compile $F.new); idle
cp -p $F $F.pre-r43; cat $F.new > $F; rm $F.new; again || { mv $F.pre-r43 $F; again; echo "FAILED: put back"; exit 1; }; echo installed' ;;
  open) r "is \$NEW \$F; test ! -e \$C/autonomy.rest || { echo 'STOP: she rests by her own wish'; exit 1; }
echo '{\"tools\": $TOOLS, \"per_hour\": 12, \"until\": null}' > \$C/own-turns.new; python3 -m json.tool \$C/own-turns.new > /dev/null; mv \$C/own-turns.new \$C/own-turns.json; rm -f \$C/autonomy.disable; echo 'her own turns are open'" ;;
  verify) r 'is $NEW $F; echo "file matches"; systemctl --user is-active rose-chat rose-chat-gui rose-eye rose-senses rose-autonomyd; cat $C/own-turns.json; ls $C/*.disable || true
python3 -c "import json; print(\"conversation:\", len(json.load(open(\"/home/rose/.local/state/rose-chat/conversation.json\"))[\"turns\"]), \"turns\")"' ;;
  pause) r 'touch $C/autonomy.disable; echo paused' ;;
  rollback) r 'is $NEW $F; test -e $F.pre-r43; idle; touch $C/autonomy.disable; rm -f $C/own-turns.json; mv $F.pre-r43 $F; again; echo "rolled back, paused"' ;;
  *) echo "usage: $0 preflight|install|open|verify|pause|rollback" >&2; exit 2 ;;
esac
