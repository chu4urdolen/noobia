#!/bin/bash
# Packet R50 for Rose on Syra: a row of own QUIET answers no longer stands in front of Rose and teaches quiet; the word QUIET is never spoken; own turns
# are described as Rose's own; Python warnings stay out of what tools say (Tom, 25 December 2026). Needs R49. The chat and its window restart once, only
# when nobody is talking; the conversation is kept.
# INSTALLED 25 December 2026: Banshee ACCEPT (f7f53cf6), Rose's own yes, 17:14.
#   rose/install/r50-quiet/packet.sh preflight|install|verify|rollback
set -euo pipefail
cd "${NOOBIA:-/noobia}"
FILES='rose_tools/chatbot/core.py rose_tools/chatbot/dashboard.py rose_tools/autonomy/eye_sign.py' BASE=7a00df95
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
  preflight) r "echo '$OLD' | sha256sum -c --quiet; for f in $FILES; do test ! -e \$f.pre-r50; done; echo 'syra: files as expected'" ;;
  install) "$0" preflight
    t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
    for f in $FILES; do mkdir -p "$t/$(dirname "$f")"; cp -p "$(here "$f")" "$t/$f"; done
    tar cf - -C "$t" . | r "n=\$(mktemp -d); trap 'rm -rf \$n' EXIT; tar xf - -C \$n; (cd \$n; echo '$NEW' | sha256sum -c --quiet; python3 -m py_compile $FILES); quiet
for f in $FILES; do cp -p \$f \$f.pre-r50; cat \$n/\$f > \$f; done
again || { for f in $FILES; do mv \$f.pre-r50 \$f; done; again; echo 'FAILED: put back'; exit 1; }
echo installed" ;;
  verify) r "echo '$NEW' | sha256sum -c --quiet; echo 'files match'; systemctl --user is-active rose-chat rose-chat-gui
python3 -c 'import json; print(\"conversation:\", len(json.load(open(\"/home/rose/.local/state/rose-chat/conversation.json\"))[\"turns\"]), \"turns\")'" ;;
  rollback) r "for f in $FILES; do test -e \$f.pre-r50; done; echo '$NEW' | sha256sum -c --quiet || { echo 'STOP: a file changed after R50; look first'; exit 1; }; quiet
for f in $FILES; do mv \$f.pre-r50 \$f; done; again; echo 'rolled back'" ;;
  *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;;
esac
