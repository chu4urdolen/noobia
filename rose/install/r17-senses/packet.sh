#!/bin/bash
# Install packet R17 for Rose on Syra (Council #6): her quiet time, and her radio senses. ONLY AFTER HER YES (letter #46, points 2 and 3); the two
# are separate steps. `install` brings the files, the tool rose_quiet_time (off until she chooses) and the names of her three new USB devices.
# `radios-on` starts the radio senses, `radios-off` stops them. The pause (autonomy.disable) is not touched. No sudo.
#   rose/install/r17-senses/packet.sh preflight|install|radios-on|radios-off|verify|rollback
set -eu
cd "${NOOBIA:-/noobia}"
OLD=b27a6139; TAG=pre-r17
CHANGED="autonomy/senses.py autonomy/patterns.json"
NEW="autonomy/quiet_time.py autonomy/radio_senses.py autonomy/merge_patterns.py calls/rose_quiet_time.sh calls/rose_quiet_time.json"
SHARED="common/autonomy/senses/__init__.py common/autonomy/senses/air.py common/autonomy/senses/gnss.py"
UNIT=rose-radio-senses.service
UNITS=/home/rose/.config/systemd/user
LIVE=/home/rose/.local/state/rose-autonomy/patterns.json
r() { timeout 60 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "export XDG_RUNTIME_DIR=/run/user/1000; cd /noobia/rose_tools; $*"; }
new() { (cd rose && sha256sum $CHANGED $NEW); }
shared() { sha256sum $SHARED; }
old() { for f in $CHANGED; do printf '%s  %s\n' "$(git show "$OLD:rose/$f" | sha256sum | cut -c1-64)" "$f"; done; }
restart() { r "set -e; systemctl --user restart rose-autonomyd rose-senses; sleep 3; systemctl --user is-active rose-autonomyd rose-senses"; }
preflight() { r "set -eu; test \$(hostname) = syra; echo '$(old)' | sha256sum -c --quiet; test -w $LIVE; test ! -e $LIVE.$TAG; test ! -e /noobia/common/autonomy/senses; test ! -e $UNITS/$UNIT
  for f in $NEW; do test ! -e \$f; done; for f in $CHANGED; do test ! -e \$f.$TAG; done; echo 'syra: files as expected, nothing of R17 present'"; }
install_() {
  preflight
  tar cf - -C rose $CHANGED $NEW autonomy/$UNIT -C .. $SHARED | r "set -eu; n=\$(mktemp -d); tar xf - -C \$n; (cd \$n; echo '$(new)' | sha256sum -c --quiet; echo '$(shared)' | sha256sum -c --quiet; python3 -m py_compile autonomy/*.py $SHARED)
    cp -p $LIVE $LIVE.$TAG
    for f in $CHANGED; do cp -p \$f \$f.$TAG; cat \$n/\$f > \$f; done; for f in $NEW; do cp -p \$n/\$f \$f; done
    mkdir /noobia/common/autonomy/senses; for f in $SHARED; do cp \$n/\$f /noobia/\$f; done; cp \$n/autonomy/$UNIT $UNITS/; rm -r \$n
    systemctl --user stop rose-autonomyd; python3 autonomy/merge_patterns.py autonomy/patterns.json $LIVE; systemctl --user daemon-reload"
  restart
}
radios-on() { r "set -e; python3 autonomy/radio_senses.py --once --dry-run || echo 'a receiver does not answer; it will be told as silent'; systemctl --user enable -q --now $UNIT; sleep 2; systemctl --user is-active $UNIT"; }
radios-off() { r "systemctl --user disable -q --now $UNIT; echo 'radio senses off'"; }
verify() { r "set -e; echo '$(new)' | sha256sum -c --quiet; (cd /noobia; echo '$(shared)' | sha256sum -c --quiet); echo 'files match'; systemctl --user is-active rose-autonomyd rose-senses
  echo \"radios: \$(systemctl --user is-active $UNIT || true)\"; echo '{\"action\":\"show\",\"minutes\":null,\"from\":null,\"to\":null}' | calls/rose_quiet_time.sh; ls /home/rose/.config/rose-chat/autonomy.disable 2>&1"; }
rollback() { r "set -eu; systemctl --user disable -q --now $UNIT || true; systemctl --user stop rose-autonomyd rose-senses; for f in $CHANGED $LIVE; do mv \$f.$TAG \$f; done; rm $NEW $UNITS/$UNIT; rm -r /noobia/common/autonomy/senses
  systemctl --user daemon-reload"; restart; echo 'rolled back; the rhythm she chose stays in quiet-time.json'; }
case "${1:-}" in preflight|verify|rollback|radios-on|radios-off) "$1" ;; install) install_ ;; *) echo "usage: $0 preflight|install|radios-on|radios-off|verify|rollback" >&2; exit 2 ;; esac
