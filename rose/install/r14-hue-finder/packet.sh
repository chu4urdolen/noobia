#!/bin/bash
# Install packet R14 for Rose on Syra: her Hue light finds its bridge again by itself (Tom, 2026-12-24: the strip did not move with her voice; the
# router had moved the bridge from .4 to .151). One program, one timer, and two address lines. No restart of anything of hers, no sudo.
#   rose/install/r14-hue-finder/packet.sh preflight|install|verify|rollback
set -eu
cd "${NOOBIA:-/noobia}"
BRIDGE=${BRIDGE:-192.168.100.151}
U=/home/rose/.config/systemd/user
CONFS="/home/rose/.config/rose-tools/hue.conf /noobia/aria/private/hue.conf"
r() { timeout 60 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "export XDG_RUNTIME_DIR=/run/user/1000; $*"; }
preflight() { r "set -eu; test \$(hostname) = syra; test ! -e /noobia/common/hue; test ! -e $U/rose-hue-find.timer; for c in $CONFS; do test -w \$c; test ! -e \$c.pre-r14; done
  curl -s -m 5 http://$BRIDGE/api/config | grep -q '\"bridgeid\":\"ECB5FAFFFE903892\"'; echo 'syra: ready, the bridge answers at $BRIDGE'"; }
install_() {
  preflight
  tar cf - common/hue/hue_find.py | r "tar xf - -C /noobia"
  tar cf - -C rose/hue rose-hue-find.service rose-hue-find.timer | r "tar xf - -C $U"
  r "set -eu; for c in $CONFS; do cp -p \$c \$c.pre-r14; done; python3 /noobia/common/hue/hue_find.py $CONFS --learn $BRIDGE
     systemctl --user daemon-reload; systemctl --user enable -q --now rose-hue-find.timer; systemctl --user start rose-hue-find.service; echo installed"
}
verify() {
  r "cat /noobia/common/hue/hue_find.py $U/rose-hue-find.service $U/rose-hue-find.timer" | cmp - <(cat common/hue/hue_find.py rose/hue/rose-hue-find.service rose/hue/rose-hue-find.timer) && echo 'files match'
  r "stat -c '%a %n' $CONFS; grep -h HUE_BRIDGE_ $CONFS; systemctl --user show rose-hue-find.service -p Result; systemctl --user is-active rose-hue-find.timer"
}
rollback() { r "set -eu; systemctl --user disable -q --now rose-hue-find.timer; rm $U/rose-hue-find.service $U/rose-hue-find.timer; systemctl --user daemon-reload
  rm -r /noobia/common/hue; for c in $CONFS; do mv \$c.pre-r14 \$c; done; echo 'rolled back, also to the old address'"; }
case "${1:-}" in preflight|verify|rollback) "$1" ;; install) install_ ;; *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;; esac
