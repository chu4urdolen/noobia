#!/bin/sh
# Install packet R04-senses for Rose on Syra (after R02-inbox). From Nexus:
#   rose/install/r04-senses/packet.sh preflight|install|verify|rollback
# No sudo: files under /noobia (owned by rose on Syra), her home, and two
# user services. Stops on any mismatch.
set -eu
NOOBIA=${NOOBIA:-/noobia}
P=rose/install/r04-senses
HOST=${ROSE_SSH_HOST:-rose}
STAGE=/home/rose/.cache/rose-r04-stage
# The packet ships this commit, not the working tree: development can go on
# while the packet is reviewed, and what is installed is what was reviewed.
PIN=${PIN:-8a06714}
TREE=""
R02_INBOX=4a4900e636166a40e8377064050e499c72441f91e0ba427a57f0647946933c76
r() { timeout 120 ssh -o BatchMode=yes -o ConnectTimeout=10 "$HOST" "$@"; }

sources() {
  cd "$NOOBIA"
  TREE=$(mktemp -d)
  trap 'rm -rf "$TREE"' EXIT
  git show "$PIN:$P/FILES" > "$TREE/FILES"
  git archive "$PIN" -- $(cat "$TREE/FILES") $P/autonomy.json $P/rose-senses.service \
    $P/rose-autonomyd.service $P/MANIFEST.sha256 | tar xf - -C "$TREE"
  (cd "$TREE" && sha256sum -c --quiet $P/MANIFEST.sha256)
  echo "sources: commit $PIN, $(wc -l < "$TREE/$P/MANIFEST.sha256") files match MANIFEST.sha256"
}

preflight() {
  sources
  r "set -eu
     test -e /noobia/rose_tools/chatbot/inbox.py || { echo 'STOP: install R02-inbox first'; exit 1; }
     echo $R02_INBOX'  /noobia/rose_tools/chatbot/inbox.py' | sha256sum -c --quiet
     systemctl --user is-active rose-chat.service
     test ! -e /noobia/common; test ! -e /noobia/rose_tools/autonomy; test ! -e /noobia/rose_tools/memory
     test ! -e /noobia/rose_tools/calls/rose_note.sh; test ! -e ~/.config/rose-autonomy
     test ! -e ~/.config/systemd/user/rose-senses.service; test ! -e ~/.config/systemd/user/rose-autonomyd.service
     journalctl -n 1 --no-pager >/dev/null && echo 'journal readable by rose'
     echo 'syra: R02 installed, nothing from R04 present yet'"
}

install_() {
  preflight
  # Stage everything from the pinned commit, then check every hash on Syra.
  (cd "$TREE" && tar cf - $(cat FILES) $P/autonomy.json $P/rose-senses.service $P/rose-autonomyd.service $P/MANIFEST.sha256) \
    | r "rm -rf $STAGE; mkdir -p $STAGE; tar xf - -C $STAGE; cd $STAGE; sha256sum -c --quiet $P/MANIFEST.sha256; echo 'staged: hashes match'"
  r "set -eu; S=$STAGE
     mkdir -p /noobia/common /noobia/rose_tools/autonomy /noobia/rose_tools/memory
     cp -r \$S/common/autonomy /noobia/common/
     cp \$S/rose/autonomy/* /noobia/rose_tools/autonomy/
     cp \$S/rose/memory/* /noobia/rose_tools/memory/
     install -m 775 \$S/rose/calls/rose_note.sh /noobia/rose_tools/calls/rose_note.sh
     install -m 664 \$S/rose/calls/rose_note.json /noobia/rose_tools/calls/rose_note.json
     install -d -m 700 ~/.config/rose-autonomy ~/.local/state/rose-autonomy
     install -m 600 \$S/$P/autonomy.json ~/.config/rose-autonomy/autonomy.json
     test -e ~/.local/state/rose-autonomy/patterns.json || install -m 600 \$S/rose/autonomy/patterns.json ~/.local/state/rose-autonomy/patterns.json
     install -m 644 \$S/$P/rose-senses.service \$S/$P/rose-autonomyd.service ~/.config/systemd/user/
     rm -rf \$S
     # Checks before starting anything:
     cd /noobia/rose_tools/calls && ./rose_note.sh --help | head -1
     NOOBIA=/noobia python3 /noobia/rose_tools/autonomy/senses.py --once --dry-run
     NOOBIA_VIEWS_SINK=null PYTHONPATH=/noobia/rose_tools/chatbot python3 /noobia/common/autonomy/autonomyd.py \
       --config ~/.config/rose-autonomy/autonomy.json --check
     systemctl --user daemon-reload
     systemctl --user enable --now rose-senses.service rose-autonomyd.service
     sleep 3; for u in rose-senses.service rose-autonomyd.service; do systemctl --user is-active --quiet \$u || { echo \"STOP: \$u is not active\"; exit 1; }; echo \"\$u active\"; done
     echo installed"
}

verify() {
  r "set -eu
     for u in rose-chat.service rose-senses.service rose-autonomyd.service; do systemctl --user is-active --quiet \$u || { echo \"STOP: \$u is not active\"; exit 1; }; echo \"\$u active\"; done
     stat -c '%a %n' ~/.config/rose-autonomy/autonomy.json ~/.local/state/rose-autonomy
     # One synthetic P1 line through the real journal: it should become an inbox item.
     before=\$(python3 -c 'import sqlite3,os;print(sqlite3.connect(os.path.expanduser(\"~/.local/state/rose-chat/inbox.db\")).execute(\"select count(*) from items where kind=\\\"sense\\\"\").fetchone()[0])')
     NOOBIA=/noobia python3 /noobia/common/autonomy/sense.py 1 usb device.attached device=packet_test --text 'packet test device was plugged in'
     sleep 5
     after=\$(python3 -c 'import sqlite3,os;print(sqlite3.connect(os.path.expanduser(\"~/.local/state/rose-chat/inbox.db\")).execute(\"select count(*) from items where kind=\\\"sense\\\"\").fetchone()[0])')
     echo \"sense items in inbox: \$before -> \$after\"
     test \"\$after\" -gt \"\$before\""
  echo "Rose then gets 'Your packet test was plugged in.' as an observation (not spoken automatically)."
}

rollback() {
  r "set -eu
     systemctl --user disable --now rose-autonomyd.service rose-senses.service || true
     rm -f ~/.config/systemd/user/rose-senses.service ~/.config/systemd/user/rose-autonomyd.service
     systemctl --user daemon-reload
     rm -f /noobia/rose_tools/calls/rose_note.sh /noobia/rose_tools/calls/rose_note.json
     rm -rf /noobia/rose_tools/autonomy /noobia/rose_tools/memory /noobia/common
     rm -rf ~/.config/rose-autonomy
     echo 'rolled back; state kept in ~/.local/state/rose-autonomy, rose-senses and rose-memory (delete by hand if wanted)'"
}

case "${1:-}" in
  preflight) preflight ;;
  install) install_ ;;
  verify) verify ;;
  rollback) rollback ;;
  *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;;
esac
