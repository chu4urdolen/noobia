#!/bin/bash
# R32 for Syra (Tom, 24 December 2026: "make it so that nothing can break it again"): the JBL link takes every other bound device off the built-in adapter.
# Restarts only rose-jbl-link; the JBL plays on. packet.sh install|verify|rollback
set -euo pipefail
cd "$(dirname "$0")/../../voice"
OLD=d309be9fbc70d2c5eef8e80ed45dd0949d0b655e6a88e425859ea805b3d912db
NEW=$(sha256sum < jbl_link.py | cut -c1-64)
PRE="set -euo pipefail; export XDG_RUNTIME_DIR=/run/user/1000; F=/noobia/rose_tools/voice/jbl_link.py; OLD=$OLD; NEW=$NEW; "'is() { echo "$1  $2" | sha256sum -c --quiet; }; again() { systemctl --user restart rose-jbl-link; sleep 5; systemctl --user is-active rose-jbl-link; }; '
H=${ROSE_SSH_HOST:-rose}
case "${1:-}" in
  install) ssh "$H" "$PRE"'is $OLD $F; test ! -e $F.pre-r32; cat > $F.new; is $NEW $F.new; python3 -m py_compile $F.new; cp -p $F $F.pre-r32; cat $F.new > $F; rm $F.new; again' < jbl_link.py ;;
  verify) ssh "$H" "$PRE"'is $NEW $F; systemctl --user is-active rose-jbl-link rose-jbl-keepalive; journalctl --user -u rose-jbl-link -n 3 --no-pager -o cat 2>/dev/null || true; wpctl status | grep "JBL.*vol"
python3 -c "import sys; sys.path.insert(0, \"/noobia/rose_tools/voice\"); import jbl_link as j; print(\"others on the adapter of the JBL:\", len(j.Bluez().strangers(j.adapters()[0], j.JBL)))"' ;;
  rollback) ssh "$H" "$PRE"'is $NEW $F; mv $F.pre-r32 $F; again' ;;
  *) echo "usage: $0 install|verify|rollback" >&2; exit 2 ;;
esac
