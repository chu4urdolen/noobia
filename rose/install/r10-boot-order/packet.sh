#!/bin/sh
# Install packet R10 for Rose on Syra: break the boot ordering cycle that kept rose-autonomyd from starting. No sudo.
#   rose/install/r10-boot-order/packet.sh preflight|install|verify|rollback
set -eu
D=$(cd "$(dirname "$0")" && pwd)
HOST=${ROSE_SSH_HOST:-rose}
U=/home/rose/.config/systemd/user/rose-senses.service
KEEP=/home/rose/.local/state/noobia-repairs/rose-senses.service.pre-r10
OLD=$(sha256sum "$D/../r04-senses/rose-senses.service" | cut -c1-64)
NEW=$(sha256sum "$D/rose-senses.service" | cut -c1-64)
r() { timeout 60 ssh -o BatchMode=yes -o ConnectTimeout=10 "$HOST" "$@"; }

preflight() {
  r "set -eu
     test \$(hostname) = syra
     echo '$OLD  $U' | sha256sum -c --quiet || { echo 'STOP: the unit on Syra is not the one this packet replaces'; exit 1; }
     test ! -e $KEEP || { echo 'STOP: already installed; roll back first'; exit 1; }
     test ! -e ~/.config/rose-chat/autonomy.disable || echo 'NOTE: autonomy.disable is set; the daemon will start but stay quiet'
     echo \"syra: unit as expected; rose-autonomyd is \$(systemctl --user is-active rose-autonomyd || true)\""
}
install_() {
  preflight
  r "cat > /home/rose/.cache/r10.service" < "$D/rose-senses.service"
  r "set -eu
     echo '$NEW  /home/rose/.cache/r10.service' | sha256sum -c --quiet
     mkdir -p \$(dirname $KEEP); cp -p $U $KEEP
     install -m 664 /home/rose/.cache/r10.service $U; rm -f /home/rose/.cache/r10.service
     systemctl --user daemon-reload
     systemctl --user start rose-autonomyd.service
     echo installed"
}
verify() {
  r "set -eu
     echo '$NEW  $U' | sha256sum -c --quiet
     if systemd-analyze --user verify default.target 2>&1 | grep -i 'ordering cycle'; then echo 'STOP: still a cycle'; exit 1; fi
     echo 'no ordering cycle'
     for s in rose-senses rose-autonomyd rose-reflexd rose-chat; do echo \"\$s \$(systemctl --user is-active \$s)\"; done"
}
rollback() {
  r "set -eu; test -e $KEEP
     systemctl --user stop rose-autonomyd.service
     mv $KEEP $U; systemctl --user daemon-reload; echo 'rolled back; rose-autonomyd stopped, as before'"
}
case "${1:-}" in
  preflight) preflight ;; install) install_ ;; verify) verify ;; rollback) rollback ;;
  *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;;
esac
