#!/bin/sh
# Install packet R08-code for Rose on Syra (after the R05-R08 bundle): the
# rose_code tool (Codex in ~/rose-code, Nexus first then ChatGPT) and the
# matching agent.md line. No service restart: tools and agent.md are read
# each turn. No sudo.
#   rose/install/r08-code/packet.sh preflight|install|verify|rollback
set -eu
NOOBIA=${NOOBIA:-/noobia}
P=rose/install/r08-code
PIN=${PIN:-153890e}
HOST=${ROSE_SSH_HOST:-rose}
TAG=pre-r08code
STAGE=/home/rose/.cache/rose-r08code-stage
T=/noobia/rose_tools
r() { timeout 300 ssh -o BatchMode=yes -o ConnectTimeout=10 "$HOST" "$@"; }
TREE=""

sources() {
  cd "$NOOBIA"
  TREE=$(mktemp -d); trap 'rm -rf "$TREE"' EXIT
  git archive "$PIN" -- $(cat $P/FILES) | tar xf - -C "$TREE"
  cp $P/FILES $P/MANIFEST.sha256 "$TREE/"
  (cd "$TREE" && sha256sum -c --quiet MANIFEST.sha256)
  echo "sources: commit $PIN, $(wc -l < $P/MANIFEST.sha256) files match"
}

preflight() {
  sources
  r "set -eu
     systemctl --user is-active --quiet rose-reflexd.service || { echo 'STOP: install the R05-R08 bundle first'; exit 1; }
     echo '$(cut -c1-64 $P/OLD.sha256)  $T/chatbot/agent.md' | sha256sum -c --quiet
     test ! -e $T/code; test ! -e $T/calls/rose_code.sh; test ! -e $T/chatbot/agent.md.$TAG
     codex --version | head -1
     test -s ~/.config/rose-chat/nexus.key && echo 'nexus key present (not shown)'
     echo 'syra: bundle live, agent.md as expected, no rose_code yet'"
}

install_() {
  preflight
  (cd "$TREE" && tar cf - $(cat FILES) MANIFEST.sha256) \
    | r "rm -rf $STAGE; mkdir -p $STAGE; tar xf - -C $STAGE; cd $STAGE; sha256sum -c --quiet MANIFEST.sha256; echo 'staged: hashes match'"
  r "set -eu; S=$STAGE; t=\$(mktemp -d)
     mkdir -p \$t/rose
     (cd $T && tar cf - --exclude=chatbot/.venv calls shell chatbot) | tar xf - -C \$t/rose
     ln -s $T/chatbot/.venv \$t/rose/chatbot/.venv
     cp -a \$S/rose/. \$t/rose/
     if ! (cd / && $T/chatbot/.venv/bin/python -m unittest discover -s \$t/rose/code -p 'test_*.py' 2>&1 | tail -1 | grep -qx OK); then
       rm -rf \$t $STAGE; echo 'STOP: staged tests failed; nothing changed'; exit 1; fi
     rm -rf \$t; echo 'staged tests: code OK'
     cp -p $T/chatbot/agent.md $T/chatbot/agent.md.$TAG
     mkdir -p $T/code
     install -m 664 \$S/rose/code/rose_code.py \$S/rose/code/README.md \$S/rose/code/test_rose_code.py $T/code/
     install -m 775 \$S/rose/calls/rose_code.sh $T/calls/rose_code.sh
     install -m 664 \$S/rose/calls/rose_code.json $T/calls/rose_code.json
     install -m 664 \$S/rose/chatbot/agent.md $T/chatbot/agent.md
     rm -rf $STAGE
     $T/calls/rose_code.sh --help | head -1
     echo installed"
}

verify() {
  sources >/dev/null
  r "set -eu
     cat > /tmp/.r08code.\$\$ <<'EOF'
$(sed "s#  rose/#  $T/#" "$TREE/MANIFEST.sha256")
EOF
     sha256sum -c --quiet /tmp/.r08code.\$\$; rm -f /tmp/.r08code.\$\$; echo 'installed files match'
     echo '{\"action\":\"list\",\"task\":null,\"job_id\":null}' | $T/calls/rose_code.sh
     ls $T/calls/*.sh | wc -l | sed 's/^/tools: /'"
  echo "Then let Rose try it: a small task; its result arrives as an observation naming backend nexus."
}

rollback() {
  r "set -eu
     test -e $T/chatbot/agent.md.$TAG && cp -p $T/chatbot/agent.md.$TAG $T/chatbot/agent.md
     rm -f $T/calls/rose_code.sh $T/calls/rose_code.json
     rm -rf $T/code
     echo 'rolled back; ~/rose-code and ~/.local/state/rose-code kept'"
}

case "${1:-}" in
  preflight) preflight ;;
  install) install_ ;;
  verify) verify ;;
  rollback) rollback ;;
  *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;;
esac
