#!/bin/sh
# Install packet R05-backends for Rose on Syra (after R02-inbox and R04-senses).
# Rose thinks on Nexus first (Qwen through the authenticated proxy), OpenAI as
# fallback (Tom, 2026-11-29). From Nexus:
#   rose/install/r05-backends/packet.sh preflight|install|verify|rollback
# No sudo; only the rose user's chatbot files, her private settings, one key
# file, and her user service rose-chat.service. Keys are never printed.
set -eu
NOOBIA=${NOOBIA:-/noobia}
SRC=$NOOBIA/rose/chatbot
DST=/noobia/rose_tools/chatbot
CFG=/home/rose/.config/rose-chat
HOST=${ROSE_SSH_HOST:-rose}
TAG=pre-r05
NEXUS_KEY=${NEXUS_KEY:-/home/aria/.config/noobia/gpt-oss-20b.api-key}
r() { timeout 120 ssh -o BatchMode=yes -o ConnectTimeout=10 "$HOST" "$@"; }

FILES="core.py server.py inbox.py README.md test_backends.py"
NEW="a19e20f0e71d261e6977de9e7689df41e599106aa8c6cadb46e7d1c5daf5d815  core.py
18bfd30b8a60839a01f79ee1e181a72a71f21adedf65a07f85b6902190d592af  server.py
cae8f60e9168b80425f483471f24345cbace470f05fdba4c66f79ee626c1afcb  inbox.py
6db9f137c657775b021d88cb535e120af2ff80b638e3e1c851d1ad4e43517ba7  README.md
9c4b332ffdc4f553c40529764a171f04164f55a0886c491390d3dfcce64cf96f  test_backends.py"
# What R02-inbox installed (the files R05 replaces).
OLD="aa9aafb83831a3510e8b92d1b147192573b9a4d0429c609a373cb8c00c33b8e9  core.py
201077ce84a3d666379093cb04c1ba0e31f0bc60a21ed5bd02ef5047903d8a23  server.py
4a4900e636166a40e8377064050e499c72441f91e0ba427a57f0647946933c76  inbox.py
41727622ccfcf109a33b8e4db53270e3ede366b02672a07c6ef59e7d0df8ce7d  README.md"
BACKENDS='[{"name": "nexus", "url": "http://192.168.100.106:8080/v1/responses", "model": "qwen3.8-27b", "key_file": "~/.config/rose-chat/nexus.key", "timeout": 300, "health": "http://192.168.100.106:8080/health"}, {"name": "openai", "model": "gpt-5.4-mini"}]'

sources() {
  cd "$SRC"
  git diff --quiet HEAD -- $FILES || { echo 'STOP: chatbot files differ from the committed tree'; exit 1; }
  echo "$NEW" | sha256sum -c --quiet
  test -s "$NEXUS_KEY" || { echo "STOP: no Nexus key at $NEXUS_KEY"; exit 1; }
  echo "sources: 5 files match; Nexus key present (not shown)"
}

preflight() {
  sources
  r "set -eu; cd $DST
     echo '$OLD' | sha256sum -c --quiet
     for f in core.py server.py inbox.py README.md; do test ! -e \$f.$TAG; done
     test ! -e test_backends.py; test ! -e $CFG/nexus.key; test ! -e $CFG/settings.json.$TAG
     python3 -c 'import json,os,sys; d=json.load(open(os.path.expanduser(\"~/.config/rose-chat/settings.json\"))); sys.exit(\"backends\" in d)'
     systemctl --user is-active rose-chat.service
     python3 -c 'import urllib.request; print(\"nexus health\", urllib.request.urlopen(\"http://192.168.100.106:8080/health\", timeout=5).status)'
     echo 'syra: R02 files in place, no backends yet, Nexus reachable'"
}

install_() {
  preflight
  for f in $FILES; do r "umask 022; cat > $DST/.$f.r05" < "$SRC/$f"; done
  r "set -eu; cd $DST
     echo '$NEW' | sed 's/  /  ./; s/\$/.r05/' | sha256sum -c --quiet
     for f in core.py server.py inbox.py README.md; do cp -p \$f \$f.$TAG; done
     cp -p $CFG/settings.json $CFG/settings.json.$TAG
     t=\$(mktemp -d); mkdir \$t/chatbot; cp -a ../calls ../shell \$t/; cp -p *.py \$t/chatbot/
     for f in core server inbox test_backends; do cp .\$f.py.r05 \$t/chatbot/\$f.py; done
     if ! (cd \$t/chatbot && $DST/.venv/bin/python -m unittest test_inbox test_chat test_backends 2>&1 | tail -3 | tee /dev/stderr | grep -qx OK); then
       rm -rf \$t; for f in core.py server.py inbox.py README.md; do rm -f \$f.$TAG; done; rm -f .*.r05 $CFG/settings.json.$TAG
       echo 'STOP: staged tests failed; nothing changed'; exit 1; fi
     rm -rf \$t"
  # The Nexus key travels on stdin into a 0600 file; it is never echoed.
  r "umask 077; cat > $CFG/nexus.key.tmp && test \$(wc -l < $CFG/nexus.key.tmp) -le 1 && mv $CFG/nexus.key.tmp $CFG/nexus.key && echo 'nexus key placed (0600)'" < "$NEXUS_KEY"
  r "set -eu; cd $DST
     python3 - <<'EOF'
import json, os
path = os.path.expanduser('~/.config/rose-chat/settings.json')
data = json.load(open(path))
data['backends'] = json.loads('''$BACKENDS''')
tmp = path + '.tmp'
fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, 'w') as stream:
    json.dump(data, stream)
os.replace(tmp, path)
print('settings: backends', [b['name'] for b in data['backends']])
EOF
     for f in core.py server.py inbox.py README.md test_backends.py; do mv .\$f.r05 \$f; chmod 664 \$f; done
     systemctl --user restart rose-chat.service; sleep 3
     systemctl --user is-active rose-chat.service
     echo installed"
}

verify() {
  cd "$SRC"
  r "set -eu; cd $DST
     echo '$NEW' | sha256sum -c --quiet
     systemctl --user is-active rose-chat.service
     stat -c '%a %n' $CFG/settings.json $CFG/nexus.key
     python3 -c 'import json,os; d=json.load(open(os.path.expanduser(\"~/.config/rose-chat/settings.json\"))); print(\"backends\", [b[\"name\"] for b in d[\"backends\"]])'"
  echo "Then one human turn: its reply event should say backend nexus."
}

rollback() {
  r "set -eu; cd $DST
     echo '$OLD' | sed 's/\$/.$TAG/' | sha256sum -c --quiet
     for f in core.py server.py inbox.py README.md; do cp -p \$f.$TAG \$f; done
     rm -f test_backends.py
     cp -p $CFG/settings.json.$TAG $CFG/settings.json
     rm -f $CFG/nexus.key
     systemctl --user restart rose-chat.service; sleep 3
     systemctl --user is-active rose-chat.service
     echo 'rolled back to R02 (OpenAI only); Nexus key removed'"
}

case "${1:-}" in
  preflight) preflight ;;
  install) install_ ;;
  verify) verify ;;
  rollback) rollback ;;
  *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;;
esac
