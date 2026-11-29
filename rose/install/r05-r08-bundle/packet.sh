#!/bin/sh
# Install packet R05-R08 bundle for Rose on Syra (after R02-inbox and R04-senses):
# Nexus-first thinking, background jobs, life story, reflexes, clock sense.
#   rose/install/r05-r08-bundle/packet.sh preflight|install|verify|rollback
# No sudo: files under /noobia (owned by rose on Syra) and her home, one key
# file, user services. Ships pinned commit $PIN via git archive.
set -eu
NOOBIA=${NOOBIA:-/noobia}
B=rose/install/r05-r08-bundle
PIN=${PIN:-8bf48e5}
HOST=${ROSE_SSH_HOST:-rose}
TAG=pre-b58
STAGE=/home/rose/.cache/rose-b58-stage
CFG=/home/rose/.config/rose-chat
NEXUS_KEY=${NEXUS_KEY:-/home/aria/.config/noobia/gpt-oss-20b.api-key}
BACKENDS='[{"name": "nexus", "url": "http://192.168.100.106:8080/v1/responses", "model": "qwen3.8-27b", "key_file": "~/.config/rose-chat/nexus.key", "timeout": 300, "health": "http://192.168.100.106:8080/health"}, {"name": "openai", "model": "gpt-5.4-mini"}]'
r() { timeout 300 ssh -o BatchMode=yes -o ConnectTimeout=10 "$HOST" "$@"; }
TREE=""

# Repo path -> path on Syra (her compatibility layout).
dest() { case "$1" in rose/*) echo "/noobia/rose_tools/${1#rose/}" ;; *) echo "/noobia/$1" ;; esac; }

sources() {
  cd "$NOOBIA"
  TREE=$(mktemp -d)
  trap 'rm -rf "$TREE"' EXIT
  git show "$PIN:$B/FILES" > "$TREE/FILES" 2>/dev/null || cp $B/FILES "$TREE/FILES"
  git archive "$PIN" -- $(cat "$TREE/FILES") | tar xf - -C "$TREE"
  cp $B/MANIFEST.sha256 $B/OLD.sha256 "$TREE/"
  (cd "$TREE" && sha256sum -c --quiet MANIFEST.sha256)
  test -s "$NEXUS_KEY" || { echo "STOP: no Nexus key at $NEXUS_KEY"; exit 1; }
  echo "sources: commit $PIN, $(wc -l < "$TREE/MANIFEST.sha256") files match; Nexus key present (not shown)"
}

# OLD.sha256 lists repo paths; check them at their Syra destinations.
old_check() {
  while read -r sum path; do echo "$sum  $(dest "$path")"; done < "$TREE/OLD.sha256"
}

preflight() {
  sources
  r "set -eu
     for u in rose-chat.service rose-senses.service rose-autonomyd.service; do systemctl --user is-active --quiet \$u || { echo \"STOP: \$u is not active\"; exit 1; }; echo \"\$u active\"; done
     cat > /tmp/.b58-old.$$ <<'EOF'
$(old_check)
EOF
     sha256sum -c --quiet /tmp/.b58-old.$$; rm -f /tmp/.b58-old.$$
     test ! -e /noobia/rose_tools/reflex; test ! -e /noobia/rose_tools/jobs; test ! -e /noobia/common/autonomy/reflex; test ! -e $CFG/nexus.key
     test ! -e ~/.config/systemd/user/rose-reflexd.service; test ! -e $CFG/settings.json.$TAG
     python3 -c 'import json,os,sys; d=json.load(open(os.path.expanduser(\"~/.config/rose-chat/settings.json\"))); sys.exit(\"backends\" in d)'
     python3 -c 'import urllib.request; print(\"nexus health\", urllib.request.urlopen(\"http://192.168.100.106:8080/health\", timeout=5).status)'
     echo 'syra: R02 + R04 live, files as expected, nothing from this bundle yet'"
}

install_() {
  preflight
  (cd "$TREE" && tar cf - $(cat FILES) MANIFEST.sha256) \
    | r "rm -rf $STAGE; mkdir -p $STAGE; tar xf - -C $STAGE; cd $STAGE; sha256sum -c --quiet MANIFEST.sha256; echo 'staged: hashes match'"
  # Tests on Syra against the staged code, in a copy of her layout, before anything changes.
  r "set -eu; S=$STAGE; t=\$(mktemp -d)
     mkdir -p \$t/rose \$t/common; cp -a /noobia/common/autonomy \$t/common/
     (cd /noobia/rose_tools && tar cf - --exclude=chatbot/.venv calls shell chatbot memory autonomy) | tar xf - -C \$t/rose
     ln -s /noobia/rose_tools/chatbot/.venv \$t/rose/chatbot/.venv
     cp -a \$S/rose/. \$t/rose/; cp -a \$S/common/. \$t/common/
     export NOOBIA=\$t
     fail=0
     (cd \$t/rose/chatbot && .venv/bin/python -m unittest test_inbox test_chat test_backends 2>&1 | tail -1 | grep -qx OK) || fail=1
     for d in memory jobs reflex autonomy; do
       (cd / && /noobia/rose_tools/chatbot/.venv/bin/python -m unittest discover -s \$t/rose/\$d -p 'test_*.py' 2>&1 | tail -1 | grep -qx OK) || { echo \"tests failed: \$d\"; fail=1; }
     done
     rm -rf \$t
     if [ \$fail = 1 ]; then rm -rf $STAGE; echo 'STOP: staged tests failed; nothing changed'; exit 1; fi
     echo 'staged tests: chatbot, memory, jobs, reflex, autonomy OK'"
  # Back up everything that will be replaced, then put files in place.
  r "set -eu; S=$STAGE
     for f in \$(cat <<'EOF'
$(cut -c67- "$TREE/OLD.sha256" | while read -r p; do dest "$p"; done)
EOF
); do cp -p \$f \$f.$TAG; done
     cp -p $CFG/settings.json $CFG/settings.json.$TAG
     cp -p ~/.local/state/rose-autonomy/patterns.json ~/.local/state/rose-autonomy/patterns.json.$TAG
     mkdir -p /noobia/rose_tools/jobs /noobia/rose_tools/reflex /noobia/common/autonomy/reflex
     cd \$S
     for p in \$(cat <<'EOF'
$(cat "$TREE/FILES")
EOF
); do
       case \$p in rose/*) d=/noobia/rose_tools/\${p#rose/} ;; *) d=/noobia/\$p ;; esac
       case \$p in *.sh) m=775 ;; *) m=664 ;; esac
       install -m \$m \$p \$d
     done
     echo 'files in place'"
  r "umask 077; cat > $CFG/nexus.key.tmp && test \$(wc -l < $CFG/nexus.key.tmp) -le 1 && mv $CFG/nexus.key.tmp $CFG/nexus.key && echo 'nexus key placed (0600)'" < "$NEXUS_KEY"
  r "set -eu
     python3 - <<'EOF'
import json, os
home = os.path.expanduser('~')
path = home + '/.config/rose-chat/settings.json'
data = json.load(open(path))
data['backends'] = json.loads('''$BACKENDS''')
tmp = path + '.tmp'
fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, 'w') as stream:
    json.dump(data, stream)
os.replace(tmp, path)
print('settings: backends', [b['name'] for b in data['backends']])
# New patterns join Rose's live pattern store; existing ones keep their hit counts.
store_path = home + '/.local/state/rose-autonomy/patterns.json'
store = json.load(open(store_path))
shipped = json.load(open('/noobia/rose_tools/autonomy/patterns.json'))['store']
have = {p['id'] for p in store['store']}
added = [p for p in shipped if p['id'] not in have]
store['store'] += added
tmp = store_path + '.tmp'
fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
with os.fdopen(fd, 'w') as stream:
    json.dump(store, stream, indent=1)
os.replace(tmp, store_path)
print('patterns added:', [p['id'] for p in added], 'total', len(store['store']))
EOF
     install -m 644 /noobia/rose_tools/reflex/rose-reflexd.service ~/.config/systemd/user/rose-reflexd.service
     rm -rf $STAGE
     NOOBIA=/noobia python3 /noobia/rose_tools/autonomy/senses.py --once --dry-run | python3 -c 'import json,sys; print(\"senses:\", sorted(json.load(sys.stdin)))'
     NOOBIA_VIEWS_SINK=null PYTHONPATH=/noobia/rose_tools/chatbot python3 /noobia/common/autonomy/autonomyd.py --config ~/.config/rose-autonomy/autonomy.json --check | python3 -c 'import json,sys; d=json.load(sys.stdin); print(\"autonomyd check ok\", d[\"ok\"], \"patterns\", d[\"patterns\"])'
     systemctl --user daemon-reload
     systemctl --user restart rose-chat.service rose-senses.service rose-autonomyd.service
     systemctl --user enable --now rose-reflexd.service
     sleep 3; for u in rose-chat.service rose-senses.service rose-autonomyd.service rose-reflexd.service; do systemctl --user is-active --quiet \$u || { echo \"STOP: \$u is not active\"; exit 1; }; echo \"\$u active\"; done
     echo installed"
}

verify() {
  sources >/dev/null
  r "set -eu
     cd /noobia/rose_tools
     cat > /tmp/.b58-new.$$ <<'EOF'
$(while read -r sum path; do echo "$sum  $(dest "$path")"; done < "$TREE/MANIFEST.sha256")
EOF
     sha256sum -c --quiet /tmp/.b58-new.$$; rm -f /tmp/.b58-new.$$; echo 'installed files match'
     for u in rose-chat.service rose-senses.service rose-autonomyd.service rose-reflexd.service; do systemctl --user is-active --quiet \$u || { echo \"STOP: \$u is not active\"; exit 1; }; echo \"\$u active\"; done
     stat -c '%a %n' $CFG/settings.json $CFG/nexus.key
     echo '{\"action\":\"list\",\"name\":null,\"pattern\":null,\"example\":null,\"counter_example\":null,\"script\":null,\"description\":null}' | calls/rose_reflex.sh
     echo '{\"action\":\"show\",\"day\":null,\"yesterday\":null,\"milestone\":null}' | calls/rose_memory.sh
     ls calls/*.sh | wc -l | sed 's/^/tools: /'"
  echo "Then one human turn: its reply event should say backend nexus."
}

rollback() {
  cd "$NOOBIA"
  r "set -eu
     systemctl --user disable --now rose-reflexd.service || true
     rm -f ~/.config/systemd/user/rose-reflexd.service; systemctl --user daemon-reload
     for f in \$(cat <<'EOF'
$(cut -c67- $B/OLD.sha256 | while read -r p; do dest "$p"; done)
EOF
); do test -e \$f.$TAG && cp -p \$f.$TAG \$f; done
     cp -p $CFG/settings.json.$TAG $CFG/settings.json
     cp -p ~/.local/state/rose-autonomy/patterns.json.$TAG ~/.local/state/rose-autonomy/patterns.json
     rm -f $CFG/nexus.key /noobia/rose_tools/chatbot/test_backends.py
     rm -f /noobia/rose_tools/calls/rose_job.* /noobia/rose_tools/calls/rose_memory.* /noobia/rose_tools/calls/rose_reflex.*
     rm -f /noobia/rose_tools/memory/lifestory.py /noobia/rose_tools/memory/test_lifestory.py /noobia/rose_tools/memory/test_rose_notes.py
     rm -f /noobia/rose_tools/autonomy/test_senses.py
     rm -rf /noobia/rose_tools/jobs /noobia/rose_tools/reflex /noobia/common/autonomy/reflex
     systemctl --user restart rose-chat.service rose-senses.service rose-autonomyd.service
     sleep 3; for u in rose-chat.service rose-senses.service rose-autonomyd.service; do systemctl --user is-active --quiet \$u || { echo \"STOP: \$u is not active\"; exit 1; }; echo \"\$u active\"; done
     echo 'rolled back to R02 + R04; state in ~/.local/state/rose-{reflex,jobs,memory} kept'"
}

case "${1:-}" in
  preflight) preflight ;;
  install) install_ ;;
  verify) verify ;;
  rollback) rollback ;;
  *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;;
esac
