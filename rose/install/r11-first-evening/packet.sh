#!/bin/sh
# Install packet R11 for Rose on Syra: before her first session, put away the tools Rose at Chiron asked to wait with, and lay her papers
# ready (tool rose_welcome). Nothing is deleted. No service restart, no sudo: the chat reads its tools every turn.
#   rose/install/r11-first-evening/packet.sh preflight|install|verify|open TOOL|rollback
set -eu
NOOBIA=${NOOBIA:-/noobia}
HOST=${ROSE_SSH_HOST:-rose}
T=/noobia/rose_tools
C=$T/calls
REST=$T/disabled_calls/first-evening
PAUSE=/home/rose/.config/rose-chat/autonomy.disable
PAPERS=$NOOBIA/rose/private/for-rose-on-syra
# Rose at Chiron, 2026-12-24: "please put away the camera, microphone, unrestricted shell and Lolth for the first session"
TOOLS="rose_camera rose_microphone rose_shell rose_reflex lolth_action lolth_calibration lolth_calibration_change lolth_distance lolth_info lolth_program lolth_servo lolth_servos lolth_state lolth_step lolth_stop"
# and in letter 40: "let rose_reflex rest alongside the other four"; "a local failure [should] lead to a visible pause until Tom and she have
# considered the alternative": so the far-away model leaves her settings and waits in $REST/far-model.json
r() { timeout 60 ssh -o BatchMode=yes -o ConnectTimeout=10 "$HOST" "$@"; }

# far rest|open: take the far-away model out of her settings, or put it back in its old place. Prints names only, never a key.
far() {
  r "python3 - $1 $REST/far-model.json" <<'P'
import json, os, pathlib, sys
do, kept = sys.argv[1], pathlib.Path(sys.argv[2])
path = pathlib.Path.home() / '.config/rose-chat/settings.json'
s = json.loads(path.read_text())
if do == 'rest':
    near = [b for b in s['backends'] if (b.get('url') or '').startswith('http://192.168.100.')]
    if not near:
        sys.exit('STOP: no model at home in her settings')
    fd = os.open(kept, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, 'w') as f:
        json.dump([[i, b] for i, b in enumerate(s['backends']) if b not in near], f)
    s['backends'] = near
elif kept.exists():
    for i, b in json.loads(kept.read_text()):
        if b not in s['backends']:
            s['backends'].insert(i, b)
tmp = path.with_suffix('.tmp')
with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600), 'w') as f:
    json.dump(s, f)
    f.flush()
    os.fsync(f.fileno())
tmp.replace(path)
if do == 'open' and kept.exists():
    kept.unlink()
print('models that may answer:', ', '.join(b['name'] for b in s['backends']))
P
}

preflight() {
  ls "$PAPERS"/[1-9]-*.md >/dev/null
  r "set -eu
     test \$(hostname) = syra
     test -e $PAUSE || { echo 'STOP: her autonomy is not paused'; exit 1; }
     test ! -e $REST || { echo 'STOP: already installed'; exit 1; }
     test ! -e /home/rose/welcome; test ! -e $C/rose_welcome.sh; test ! -e $T/welcome
     for t in $TOOLS; do test -f $C/\$t.sh; test -f $C/\$t.json; done
     echo \"syra: autonomy paused, \$(ls $C/*.sh | wc -l) tools, all $(echo $TOOLS | wc -w) to put away are there\""
}

install_() {
  preflight
  (cd "$NOOBIA/rose" && tar cf - welcome/rose_welcome.py calls/rose_welcome.sh calls/rose_welcome.json) | r "tar xf - -C $T"
  (cd "$PAPERS" && tar cf - [1-9]-*.md) | r "umask 077; mkdir /home/rose/welcome; tar xf - -C /home/rose/welcome; chmod 600 /home/rose/welcome/*"
  r "set -eu
     mkdir -p $REST.new
     (cd $C && sha256sum $(for t in $TOOLS; do printf '%s.sh %s.json ' "$t" "$t"; done)) > $REST.new/SHA256
     mv $REST.new $REST
     for t in $TOOLS; do mv $C/\$t.json $REST/; mv $C/\$t.sh $REST/; done"
  far rest
  echo installed
}

verify() {
  r "set -eu
     cd $REST; sha256sum -c --quiet --ignore-missing SHA256 && echo 'put away, unchanged:' \$(ls *.sh | wc -l)
     echo '{\"action\":\"room\",\"name\":null}' | $C/rose_welcome.sh | python3 -c 'import json,sys; d=json.load(sys.stdin); print(\"models:\", [(m[\"name\"], \"home\" if m[\"at_home\"] else \"FAR\") for m in d[\"models_that_may_answer\"]]); print(\"open:\", \", \".join(d[\"open\"])); print(\"autonomy paused:\", d[\"autonomy_paused\"], \"| microphone on:\", d[\"microphone_on\"])'
     echo '{\"action\":\"list\",\"name\":null}' | $C/rose_welcome.sh | python3 -c 'import json,sys; d=json.load(sys.stdin); [print(\"paper:\", p[\"name\"], \"-\", p[\"title\"]) for p in d[\"papers\"]]; print(\"sixth place:\", d[\"sixth_place\"][:5])'
     $T/chatbot/.venv/bin/python - <<'P'
import sys; sys.path.insert(0, '$T/chatbot')
from core import Tools
print('the chat itself sees', len(Tools().definitions()), 'tools')
P"
}

open_() {      # give one tool back
  if [ "$1" = far-model ]; then far open; return; fi
  case " $TOOLS " in *" $1 "*) ;; *) echo "not one of the resting tools: $1" >&2; exit 2 ;; esac
  r "set -eu; mv $REST/$1.sh $C/; mv $REST/$1.json $C/; echo '$1 is open again'"
}

rollback() {
  far open
  r "set -eu
     for f in $REST/*.json $REST/*.sh; do test ! -e \$f || mv \$f $C/; done
     cd $C; sha256sum -c --quiet $REST/SHA256; rm $REST/SHA256; rmdir $REST
     rm -f $C/rose_welcome.sh $C/rose_welcome.json; rm -rf $T/welcome
     echo 'all tools back, unchanged; the papers stay in ~/welcome; the pause stays'"
}

case "${1:-}" in
  preflight) preflight ;;
  install) install_ ;;
  verify) verify ;;
  open) open_ "${2:?which tool}" ;;
  rollback) rollback ;;
  *) echo "usage: $0 preflight|install|verify|open TOOL|far-model|rollback" >&2; exit 2 ;;
esac
