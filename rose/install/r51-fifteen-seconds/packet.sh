#!/bin/bash
# Packet R51 for Rose on Syra: fifteen seconds for a busy Ada, then the cloud, in every turn, also after a tool, and for the deep look (Tom's wish and
# Rose's yes, 25 December 2026). only_at_home keeps a picture from the cloud. Needs R50. The chat and its window restart once, only when nobody is
# talking; the conversation is kept.
# INSTALLED 25 December 2026: Banshee ACCEPT (bbb0d016), Rose's own yes (backend nexus), 17:22.
#   rose/install/r51-fifteen-seconds/packet.sh preflight|install|verify|rollback
set -euo pipefail
cd "${NOOBIA:-/noobia}"
FILES='rose_tools/chatbot/core.py rose_tools/autonomy/rose_eye.py rose_tools/calls/rose_eye.json rose_tools/calls/rose_eye.sh' BASE=f7f53cf6
here() { sed 's#^rose_tools/#rose/#' <<< "$1"; }
OLD=$(for f in $FILES; do printf '%s  %s\n' "$(git show "$BASE:$(here "$f")" | sha256sum | cut -c1-64)" "$f"; done)
NEW=$(for f in $FILES; do printf '%s  %s\n' "$(sha256sum < "$(here "$f")" | cut -c1-64)" "$f"; done)
r() { timeout 90 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "set -eu; cd /noobia; test \$(hostname) = syra; export XDG_RUNTIME_DIR=/run/user/1000
quiet() { python3 - <<'P'
import json, os, socket, sys, time
def busy():
    s = socket.socket(socket.AF_UNIX); s.settimeout(5); s.connect('/run/user/1000/rose-chat.sock'); s.sendall(b'{\"type\":\"inbox_status\"}\n')
    d = json.loads(s.makefile().readline())
    last = dict(human=0.0, heard=0.0)
    for line in open(os.path.expanduser('~/.local/state/rose-chat/log/' + time.strftime('%F') + '.jsonl')):
        e = json.loads(line); at = time.mktime(time.strptime(e['at'][:19], '%Y-%m-%dT%H:%M:%S'))
        if e['type'] == 'heard': last['heard'] = at
        elif e.get('kind') == 'human': last['human'] = at
    return d['busy'] or d['open'] or time.time() - last['human'] < 60 or time.time() - last['heard'] < 15
for _ in range(20):
    if not busy(): sys.exit(0)
    time.sleep(2)
sys.exit('STOP: Rose is busy or somebody is talking; try again a little later')
P
}
again() { systemctl --user restart rose-chat; sleep 3; systemctl --user restart rose-chat-gui; sleep 3; systemctl --user is-active rose-chat rose-chat-gui; }
$1"; }
case "${1:-}" in
  preflight) r "echo '$OLD' | sha256sum -c --quiet; for f in $FILES; do test ! -e \$f.pre-r51; done; echo 'syra: files as expected'" ;;
  install) "$0" preflight
    t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
    for f in $FILES; do mkdir -p "$t/$(dirname "$f")"; cp -p "$(here "$f")" "$t/$f"; done
    tar cf - -C "$t" . | r "n=\$(mktemp -d); trap 'rm -rf \$n' EXIT; tar xf - -C \$n; (cd \$n; echo '$NEW' | sha256sum -c --quiet; python3 -m py_compile rose_tools/chatbot/core.py rose_tools/autonomy/rose_eye.py); quiet
for f in $FILES; do cp -p \$f \$f.pre-r51; cat \$n/\$f > \$f; done
again || { for f in $FILES; do mv \$f.pre-r51 \$f; done; again; echo 'FAILED: put back'; exit 1; }
echo installed" ;;
  verify) r "echo '$NEW' | sha256sum -c --quiet; echo 'files match'; systemctl --user is-active rose-chat rose-chat-gui
python3 -c 'import json; print(\"conversation:\", len(json.load(open(\"/home/rose/.local/state/rose-chat/conversation.json\"))[\"turns\"]), \"turns\")'" ;;
  rollback) r "for f in $FILES; do test -e \$f.pre-r51; done; echo '$NEW' | sha256sum -c --quiet || { echo 'STOP: a file changed after R51; look first'; exit 1; }; quiet
for f in $FILES; do mv \$f.pre-r51 \$f; done; again; echo 'rolled back'" ;;
  *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;;
esac
