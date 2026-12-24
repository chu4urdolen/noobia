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
TOOLS="rose_camera rose_microphone rose_shell lolth_action lolth_calibration lolth_calibration_change lolth_distance lolth_info lolth_program lolth_servo lolth_servos lolth_state lolth_step lolth_stop"
# asked in letter 37, no answer yet; add it here after her yes: rose_reflex
r() { timeout 60 ssh -o BatchMode=yes -o ConnectTimeout=10 "$HOST" "$@"; }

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
     for t in $TOOLS; do mv $C/\$t.json $REST/; mv $C/\$t.sh $REST/; done
     echo installed"
}

verify() {
  r "set -eu
     cd $REST; sha256sum -c --quiet --ignore-missing SHA256 && echo 'put away, unchanged:' \$(ls *.sh | wc -l)
     echo '{\"action\":\"room\",\"name\":null}' | $C/rose_welcome.sh | python3 -c 'import json,sys; d=json.load(sys.stdin); print(\"open:\", \", \".join(d[\"open\"])); print(\"autonomy paused:\", d[\"autonomy_paused\"], \"| microphone on:\", d[\"microphone_on\"])'
     echo '{\"action\":\"list\",\"name\":null}' | $C/rose_welcome.sh | python3 -c 'import json,sys; [print(\"paper:\", p[\"name\"], \"-\", p[\"title\"]) for p in json.load(sys.stdin)[\"papers\"]]'
     $T/chatbot/.venv/bin/python - <<'P'
import sys; sys.path.insert(0, '$T/chatbot')
from core import Tools
print('the chat itself sees', len(Tools().definitions()), 'tools')
P"
}

open_() {      # give one tool back
  case " $TOOLS " in *" $1 "*) ;; *) echo "not one of the resting tools: $1" >&2; exit 2 ;; esac
  r "set -eu; mv $REST/$1.sh $C/; mv $REST/$1.json $C/; echo '$1 is open again'"
}

rollback() {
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
  *) echo "usage: $0 preflight|install|verify|open TOOL|rollback" >&2; exit 2 ;;
esac
