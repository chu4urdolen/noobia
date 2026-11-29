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
NEW_INBOX=4a4900e636166a40e8377064050e499c72441f91e0ba427a57f0647946933c76
NEW_SERVER=201077ce84a3d666379093cb04c1ba0e31f0bc60a21ed5bd02ef5047903d8a23
NEW_CORE=aa9aafb83831a3510e8b92d1b147192573b9a4d0429c609a373cb8c00c33b8e9
NEW_README=41727622ccfcf109a33b8e4db53270e3ede366b02672a07c6ef59e7d0df8ce7d
NEW_TEST=2235dd0a908c82e74c7323e24d93009f147a1a307008dfff8386dde8989aecba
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
     # Tests run against the staged copies, in a copy of Rose's real layout
     # (chatbot/ beside calls/ and shell/), before anything goes live.
     t=\$(mktemp -d); mkdir \$t/chatbot; cp -a ../calls ../shell \$t/; cp -p *.py \$t/chatbot/
     for f in inbox server core test_inbox; do cp .\$f.py.r02 \$t/chatbot/\$f.py; done
     if ! (cd \$t/chatbot && $DST/.venv/bin/python -m unittest test_inbox test_chat 2>&1 | tail -3 | tee /dev/stderr | grep -qx OK); then
       rm -rf \$t; for f in server.py core.py README.md; do rm -f \$f.$TAG; done; rm -f .*.r02
       echo 'STOP: staged tests failed; nothing changed'; exit 1; fi
     rm -rf \$t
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
s.connect('/run/user/%d/rose-chat.sock' % __import__('os').getuid())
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
