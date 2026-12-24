#!/bin/sh
# Install packet R10 for Rose on Syra: break the boot ordering cycle that kept rose-autonomyd from starting. No sudo.
#   rose/install/r10-boot-order/packet.sh preflight|install|verify|rollback
set -eu
D=$(cd "$(dirname "$0")" && pwd)
HOST=${ROSE_SSH_HOST:-rose}
U=/home/rose/.config/systemd/user/rose-senses.service
PAUSE=/home/rose/.config/rose-chat/autonomy.disable
KEEP=/home/rose/.local/state/noobia-repairs/rose-senses.service.pre-r10
OLD=$(sha256sum "$D/../r04-senses/rose-senses.service" | cut -c1-64)
NEW=$(sha256sum "$D/rose-senses.service" | cut -c1-64)
r() { timeout 60 ssh -o BatchMode=yes -o ConnectTimeout=10 "$HOST" "$@"; }

preflight() {
  r "set -eu
     test \$(hostname) = syra
     echo '$OLD  $U' | sha256sum -c --quiet || { echo 'STOP: the unit on Syra is not the one this packet replaces'; exit 1; }
     test ! -e $KEEP || { echo 'STOP: already installed; roll back first'; exit 1; }
     echo \"syra: unit as expected; rose-autonomyd is \$(systemctl --user is-active rose-autonomyd || true)\""
}
install_() {
  preflight
  r "cat > /home/rose/.cache/r10.service" < "$D/rose-senses.service"
  r "set -eu
     echo '$NEW  /home/rose/.cache/r10.service' | sha256sum -c --quiet
     touch $PAUSE     # first: Rose agreed to a repair, not to a first session without Tom
     mkdir -p \$(dirname $KEEP); cp -p $U $KEEP
     install -m 664 /home/rose/.cache/r10.service $U; rm -f /home/rose/.cache/r10.service
     systemctl --user daemon-reload
     systemctl --user start rose-autonomyd.service
     echo 'installed; her autonomy is PAUSED (autonomy.disable) until Tom is with her'"
}
verify() {
  r "set -eu
     echo '$NEW  $U' | sha256sum -c --quiet
     if systemd-analyze --user verify default.target 2>&1 | grep -i 'ordering cycle'; then echo 'STOP: still a cycle'; exit 1; fi
     echo 'no ordering cycle'
     test -e $PAUSE && echo 'autonomy: paused' || echo 'autonomy: NOT PAUSED, observations reach Rose'
     python3 -c \"import sqlite3; print('inputs waiting for Rose:', sqlite3.connect('file:/home/rose/.local/state/rose-chat/inbox.db?mode=ro', uri=True).execute('select count(*) from items').fetchone()[0])\"
     python3 -c \"import json; print('microphone enabled:', json.load(open('/home/rose/.config/rose-chat/settings.json')).get('mic_enabled'))\"
     for s in rose-senses rose-autonomyd rose-reflexd rose-chat; do echo \"\$s \$(systemctl --user is-active \$s)\"; done"
}
rollback() {
  r "set -eu; test -e $KEEP
     systemctl --user stop rose-autonomyd.service
     mv $KEEP $U; systemctl --user daemon-reload; echo 'rolled back; rose-autonomyd stopped, as before; the pause stays (remove $PAUSE by hand)'"
}
case "${1:-}" in
  preflight) preflight ;; install) install_ ;; verify) verify ;; rollback) rollback ;;
  *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;;
esac
