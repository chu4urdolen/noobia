#!/bin/sh
# Install packet R02-inbox for Rose on Syra. Run from Nexus:
#   rose/install/r02-inbox/packet.sh preflight|install|verify|rollback
# Every step is bounded, prints what it checked, and stops on a mismatch.
# No sudo, no system units: only the rose user's chatbot files and her
# user service rose-chat.service.
set -eu
NOOBIA=${NOOBIA:-/noobia}
SRC=$NOOBIA/rose/chatbot
DST=/noobia/rose_tools/chatbot             # Syra's layout
HOST=${ROSE_SSH_HOST:-rose}
TAG=pre-r02
r() { timeout 60 ssh -o BatchMode=yes -o ConnectTimeout=10 "$HOST" "$@"; }

# New files (repo commit with this packet) and the files they replace on Syra.
NEW_INBOX=a7fae7e7179d8dfe7059dce32b3bc270d51079de23765441aea1623939277350
NEW_SERVER=d5e6825c6d062db7b6e3842d3d2da29a011eedcd949b38164aa6fc957ce6de36
NEW_CORE=2c7b0cda91a6c4b5f520eeacb15a04c0760b4e1031e3f678bcd1f765e0d58ae6
NEW_README=41727622ccfcf109a33b8e4db53270e3ede366b02672a07c6ef59e7d0df8ce7d
NEW_TEST=33ee177ce9357a24b43c5ca1f6ae079522e7343ccadfa8319125b4c66c3ce696
OLD_SERVER=4c8a3e5ea6154e217669832a607cf4543b6fc20804df1ed3d020940ff259031b
OLD_CORE=6bad221d243fe7eb05f790def1e5e39d89aedcdaf6fe07c5da88d060ff3ac9dc
OLD_README=26dc6497650f28cf85f168b507677465bf4870738c0c6cabdfbda2df23b13917

check_sources() {
  cd "$SRC"
  printf '%s  inbox.py\n%s  server.py\n%s  core.py\n%s  README.md\n%s  test_inbox.py\n' \
    $NEW_INBOX $NEW_SERVER $NEW_CORE $NEW_README $NEW_TEST | sha256sum -c --quiet
  echo "sources: 5 files match the packet hashes"
}

preflight() {
  check_sources
  r "set -eu; cd $DST
     printf '%s  server.py\n%s  core.py\n%s  README.md\n' $OLD_SERVER $OLD_CORE $OLD_README | sha256sum -c --quiet
     test ! -e inbox.py; test ! -e server.py.$TAG; test ! -e core.py.$TAG; test ! -e README.md.$TAG
     systemctl --user is-active rose-chat.service
     .venv/bin/python -c 'import jsonschema, sqlite3; print(\"python ok, sqlite\", sqlite3.sqlite_version)'
     df -h --output=avail \$HOME | tail -1 | sed 's/^/free on home: /'
     echo 'syra: old hashes match, no backups or inbox yet, rose-chat active'"
}

install_() {
  preflight
  for f in inbox.py server.py core.py README.md test_inbox.py; do
    r "umask 022; cat > $DST/.$f.r02" < "$SRC/$f"
  done
  r "set -eu; cd $DST
     printf '%s  .inbox.py.r02\n%s  .server.py.r02\n%s  .core.py.r02\n%s  .README.md.r02\n%s  .test_inbox.py.r02\n' \
       $NEW_INBOX $NEW_SERVER $NEW_CORE $NEW_README $NEW_TEST | sha256sum -c --quiet
     for f in server.py core.py README.md; do cp -p \$f \$f.$TAG; done
     # Tests run against the staged copies before anything goes live.
     t=\$(mktemp -d); cp -p *.py \$t/; for f in inbox server core test_inbox; do cp .\$f.py.r02 \$t/\$f.py; done
     (cd \$t && $DST/.venv/bin/python -m unittest test_inbox test_chat 2>&1 | tail -3); rm -rf \$t
     for f in inbox.py server.py core.py README.md test_inbox.py; do mv .\$f.r02 \$f; chmod 664 \$f; done
     systemctl --user restart rose-chat.service; sleep 3
     systemctl --user is-active rose-chat.service
     echo installed"
}

verify() {
  r "set -eu; cd $DST
     printf '%s  inbox.py\n%s  server.py\n%s  core.py\n' $NEW_INBOX $NEW_SERVER $NEW_CORE | sha256sum -c --quiet
     systemctl --user is-active rose-chat.service
     stat -c '%a %n' \$HOME/.local/state/rose-chat \$HOME/.local/state/rose-chat/inbox.db
     .venv/bin/python - <<'EOF'
import json, socket
s = socket.socket(socket.AF_UNIX); s.settimeout(5)
s.connect('/run/user/1000/rose-chat.sock')
s.sendall(b'{\"type\":\"inbox_status\"}\n')
print('inbox_status', s.makefile().readline().strip())
EOF"
  echo "Then one human turn (she answers aloud once), and inbox_status again: acked +1."
}

rollback() {
  r "set -eu; cd $DST
     printf '%s  server.py.$TAG\n%s  core.py.$TAG\n%s  README.md.$TAG\n' $OLD_SERVER $OLD_CORE $OLD_README | sha256sum -c --quiet
     for f in server.py core.py README.md; do cp -p \$f.$TAG \$f; done
     rm -f inbox.py test_inbox.py
     systemctl --user restart rose-chat.service; sleep 3
     systemctl --user is-active rose-chat.service
     echo 'rolled back; inbox.db kept in ~/.local/state/rose-chat (delete by hand if wanted)'"
}

case "${1:-}" in
  preflight) preflight ;;
  install) install_ ;;
  verify) verify ;;
  rollback) rollback ;;
  *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;;
esac
