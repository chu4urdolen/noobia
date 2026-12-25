#!/bin/bash
# Packet R45 for Rose on Syra: "love" sends the last minute instead of the last 30 seconds (Tom, 25 December 2026). Chat and window restart once, only
# when nothing was heard or said for a minute; the conversation is kept.
# INSTALLED 25 December 2026, 15:09: Banshee ACCEPT, Rose's own yes (message 5596).
#   rose/install/r45-one-minute/packet.sh preflight|install|verify|rollback
set -euo pipefail
cd "${NOOBIA:-/noobia}"
FILES='server.py dashboard.py agent.md' BASE=f094d20c
OLD=$(for f in $FILES; do printf '%s  %s\n' "$(git show "$BASE:rose/chatbot/$f" | sha256sum | cut -c1-64)" "$f"; done)
NEW=$(for f in $FILES; do printf '%s  %s\n' "$(sha256sum < "rose/chatbot/$f" | cut -c1-64)" "$f"; done)
r() { timeout 60 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "set -eu; cd /noobia/rose_tools/chatbot; test \$(hostname) = syra; export XDG_RUNTIME_DIR=/run/user/1000
quiet() { python3 -c 'import json,os,socket,sys,time
s=socket.socket(socket.AF_UNIX); s.settimeout(5); s.connect(\"/run/user/1000/rose-chat.sock\"); s.sendall(b\"{\\\"type\\\":\\\"inbox_status\\\"}\\n\")
d=json.loads(s.makefile().readline())
log=os.path.expanduser(\"~/.local/state/rose-chat/log/\"+time.strftime(\"%F\")+\".jsonl\")
sys.exit(\"STOP: Rose is busy\" if d[\"busy\"] or d[\"open\"] else \"STOP: somebody was talking less than a minute ago\" if time.time()-os.path.getmtime(log)<60 else 0)'; }
again() { systemctl --user restart rose-chat; sleep 3; systemctl --user restart rose-chat-gui; sleep 3; systemctl --user is-active rose-chat rose-chat-gui; }
$1"; }
case "${1:-}" in
  preflight) r "echo '$OLD' | sha256sum -c --quiet; for f in $FILES; do test ! -e \$f.pre-r45; done; quiet; echo 'syra: files as expected, it is quiet'" ;;
  install) "$0" preflight
    tar cf - -C rose/chatbot $FILES | r "n=\$(mktemp -d); trap 'rm -rf \$n' EXIT; tar xf - -C \$n; (cd \$n; echo '$NEW' | sha256sum -c --quiet; python3 -m py_compile server.py dashboard.py); quiet
for f in $FILES; do cp -p \$f \$f.pre-r45; cat \$n/\$f > \$f; done
again || { for f in $FILES; do mv \$f.pre-r45 \$f; done; again; echo 'FAILED: put back'; exit 1; }; echo installed" ;;
  verify) r "echo '$NEW' | sha256sum -c --quiet; echo 'files match'; systemctl --user is-active rose-chat rose-chat-gui
echo '{\"type\":\"microphone_status\"}' | timeout 3 python3 -c 'import socket,sys; s=socket.socket(socket.AF_UNIX); s.connect(\"/run/user/1000/rose-chat.sock\"); s.sendall(sys.stdin.buffer.read()); print(s.makefile().readline().strip())'
python3 -c 'import json; print(\"conversation:\", len(json.load(open(\"/home/rose/.local/state/rose-chat/conversation.json\"))[\"turns\"]), \"turns\")'" ;;
  rollback) r "for f in $FILES; do test -e \$f.pre-r45; done; echo '$NEW' | sha256sum -c --quiet || { echo 'STOP: a file changed after R45; look first'; exit 1; }
quiet; for f in $FILES; do mv \$f.pre-r45 \$f; done; again; echo 'rolled back'" ;;
  *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;;
esac
