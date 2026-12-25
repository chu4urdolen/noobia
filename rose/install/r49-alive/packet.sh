#!/bin/bash
# Packet R49 for Rose on Syra: Rose may speak aloud in own turns; eye and ear tell changes nearly at once (somebody comes, moves, leaves; light; sounds);
# fifteen quiet minutes offer Rose the time. Rose's yes to all three and Tom's wish, 25 December 2026. Needs R48 and R46. The chat and its window restart
# once, only when nobody is talking; the conversation is kept. The eye and the ear stay as Rose left them.
# INSTALLED 25 December 2026: Banshee ACCEPT (7a00df95), Rose's own yes to voice, eye, quiet time, forty turns and the restart, 17:05.
#   rose/install/r49-alive/packet.sh preflight|install|verify|rollback
set -euo pipefail
cd "${NOOBIA:-/noobia}"
FILES='rose_tools/chatbot/core.py rose_tools/autonomy/rose_eye.py common/autonomy/senses/ear.py' BASE=f0043cc0 PER_HOUR=${PER_HOUR:-40}
here() { sed 's#^rose_tools/#rose/#' <<< "$1"; }
OLD=$(for f in $FILES; do printf '%s  %s\n' "$(git show "$BASE:$(here "$f")" | sha256sum | cut -c1-64)" "$f"; done)
NEW=$(for f in $FILES; do printf '%s  %s\n' "$(sha256sum < "$(here "$f")" | cut -c1-64)" "$f"; done)
r() { timeout 90 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "set -eu; cd /noobia; test \$(hostname) = syra; export XDG_RUNTIME_DIR=/run/user/1000
C=~/.config/rose-chat LIVE=~/.local/state/rose-autonomy/patterns.json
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
again() { systemctl --user restart rose-chat; sleep 3; systemctl --user restart rose-chat-gui rose-eye rose-ear; sleep 3; systemctl --user is-active rose-chat rose-chat-gui rose-eye rose-ear; }
$1"; }
case "${1:-}" in
  preflight) r "echo '$OLD' | sha256sum -c --quiet; for f in $FILES; do test ! -e \$f.pre-r49; done; test ! -e \$LIVE.r49-added; echo 'syra: files as expected'" ;;
  install) "$0" preflight
    t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
    for f in $FILES; do mkdir -p "$t/$(dirname "$f")"; cp -p "$(here "$f")" "$t/$f"; done; cp rose/autonomy/patterns.json "$t/"
    tar cf - -C "$t" . | r "n=\$(mktemp -d); trap 'rm -rf \$n' EXIT; tar xf - -C \$n; (cd \$n; echo '$NEW' | sha256sum -c --quiet; python3 -m py_compile $FILES); quiet
cp -p \$C/own-turns.json \$C/own-turns.json.pre-r49
for f in $FILES; do cp -p \$f \$f.pre-r49; cat \$n/\$f > \$f; done
again || { for f in $FILES; do mv \$f.pre-r49 \$f; done; mv \$C/own-turns.json.pre-r49 \$C/own-turns.json; again; echo 'FAILED: put back'; exit 1; }
systemctl --user stop rose-autonomyd; trap 'systemctl --user start rose-autonomyd; rm -rf \$n' EXIT
python3 rose_tools/autonomy/merge_patterns.py add \$n/patterns.json \$LIVE \$LIVE.r49-added
python3 - $PER_HOUR <<'P'
import json, os, pathlib, sys
def change(path, how):
    d = json.loads(path.read_text()); how(d); n = path.with_suffix('.new'); n.write_text(json.dumps(d, ensure_ascii=False)); os.chmod(n, path.stat().st_mode & 0o777); os.replace(n, path)
def turns(d):
    d['tools'] += ['rose_speech'] * ('rose_speech' not in d['tools']); d['per_hour'] = int(sys.argv[1])
def light(d):
    for p in d['store']:
        if p['id'] == 'rose-eye-light': p['cooldown_s'] = 15
home = pathlib.Path.home()
change(home / '.config/rose-chat/own-turns.json', turns); change(home / '.local/state/rose-autonomy/patterns.json', light)
P
echo '{\"action\": \"set\", \"minutes\": 15, \"from\": null, \"to\": null}' | rose_tools/calls/rose_quiet_time.sh; echo installed" ;;
  verify) r "echo '$NEW' | sha256sum -c --quiet; echo 'files match'; systemctl --user is-active rose-chat rose-chat-gui rose-eye rose-ear rose-autonomyd; cat \$C/own-turns.json \$C/quiet-time.json \$LIVE.r49-added; echo
for t in eye ear; do echo '{\"action\": \"show\"}' | rose_tools/calls/rose_\$t.sh; done" ;;
  rollback) r "for f in $FILES; do test -e \$f.pre-r49; done; echo '$NEW' | sha256sum -c --quiet || { echo 'STOP: a file changed after R49; look first'; exit 1; }; quiet
for f in $FILES; do mv \$f.pre-r49 \$f; done; mv \$C/own-turns.json.pre-r49 \$C/own-turns.json; rm -f \$C/quiet-time.json; again
systemctl --user stop rose-autonomyd; trap 'systemctl --user start rose-autonomyd' EXIT
python3 rose_tools/autonomy/merge_patterns.py remove \$LIVE.r49-added \$LIVE; rm -f \$LIVE.r49-added; echo 'rolled back'" ;;
  *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;;
esac
