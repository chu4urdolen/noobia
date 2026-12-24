#!/bin/bash
# Install packet R24 for Rose on Syra: Rose's Forge talk tool (rose_forge_say + shared forge_outbox.py).
# Sends nothing automatically; no service restart, no sudo, never touches autonomy.disable.
#   rose/install/r24-forge-talk/packet.sh preflight|install|verify|rollback
set -eu
cd "${NOOBIA:-/noobia}"
NEW="common/forge_talk/forge_outbox.py rose_tools/forge_talk/rose_forge_say.py rose_tools/forge_talk/test_rose_forge_say.py rose_tools/calls/rose_forge_say.sh rose_tools/calls/rose_forge_say.json"
CHANGED="rose_tools/calls/rose_journal.json rose_tools/calls/rose_letters.json"
TAG=pre-r24
D=/noobia
here() { echo "$1" | sed "s#^rose_tools/#rose/#"; }
r() { timeout 60 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "export XDG_RUNTIME_DIR=/run/user/1000; cd $D; $*"; }
sums() { for f in $NEW $CHANGED; do printf '%s  %s\n' "$(sha256sum < "$(here "$f")" | cut -c1-64)" "$f"; done; }
FRESH_PRESENCE='python3 -c "import json, pathlib, sys, time; p = pathlib.Path.home() / \".local/state/noobia/forge-talk/presence.json\"; d = json.loads(p.read_text()); age = time.time() - d.get(\"heartbeat\", 0); sys.exit(0 if 0 <= age < 120 else f\"STOP: presence.json is stale ({age:.0f} s old); enable Nexus outbox collection for Syra first\")"'

preflight() {
  r "set -eu
     test \$(hostname) = syra
     for f in $NEW; do test ! -e \$f; done
     for f in $CHANGED; do test -f \$f; test ! -e \$f.$TAG; done
     $FRESH_PRESENCE
     echo 'syra: fresh presence.json from Nexus, ready for R24 (rose_forge_say)'"
}

install_() {
  preflight
  t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
  for f in $NEW $CHANGED; do mkdir -p "$t/$(dirname "$f")"; cp -p "$(here "$f")" "$t/$f"; done
  tar cf - -C "$t" $NEW $CHANGED | r "set -eu
     n=\$(mktemp -d); trap 'rm -rf \"\$n\"' EXIT
     tar xf - -C \$n
     echo '$(sums)' > \$n/S
     (cd \$n && sha256sum -c --quiet S && python3 -m py_compile common/forge_talk/forge_outbox.py rose_tools/forge_talk/rose_forge_say.py rose_tools/forge_talk/test_rose_forge_say.py)
     NOOBIA=\$n python3 -c 'import sys, unittest; sys.path.insert(0, \"'\"\$n\"'/rose_tools/forge_talk\"); import test_rose_forge_say as t
suite = unittest.TestSuite(t.RoseForgeSayTests(m) for m in (\"test_who_explains_destinations_and_sends_nothing\", \"test_say_broadcast_and_status_write_outbox_entries\", \"test_refuses_self_address_and_bad_actions\", \"test_cli_json_protocol\"))
res = unittest.TextTestRunner(verbosity=1).run(suite); sys.exit(0 if res.wasSuccessful() else 1)'
     mkdir -p common/forge_talk rose_tools/forge_talk
     install -m 664 \$n/common/forge_talk/forge_outbox.py common/forge_talk/forge_outbox.py
     install -m 664 \$n/rose_tools/forge_talk/rose_forge_say.py \$n/rose_tools/forge_talk/test_rose_forge_say.py rose_tools/forge_talk/
     install -m 775 \$n/rose_tools/calls/rose_forge_say.sh rose_tools/calls/rose_forge_say.sh
     install -m 664 \$n/rose_tools/calls/rose_forge_say.json rose_tools/calls/rose_forge_say.json
     for f in $CHANGED; do cp -p \$f \$f.$TAG; cat \$n/\$f > \$f; done
     echo installed"
}

verify() {
  r "set -eu
     echo '$(sums)' | sha256sum -c --quiet
     echo 'files match'
     $FRESH_PRESENCE
     echo '{\"action\":\"who\",\"to\":null,\"message\":null,\"id\":null}' | rose_tools/calls/rose_forge_say.sh
     rose_tools/chatbot/.venv/bin/python - <<'P'
import sys; sys.path.insert(0, '/noobia/rose_tools/chatbot')
from core import Tools
names = [d['name'] for d in Tools().definitions()]
assert 'rose_forge_say' in names, 'rose_forge_say not discovered'
print('rose_forge_say discovered; total tools:', len(names))
P"
}

rollback() {
  r "set -eu
     for f in $CHANGED; do test ! -e \$f.$TAG || mv \$f.$TAG \$f; done
     rm -f $NEW
     rmdir rose_tools/forge_talk 2>/dev/null || true
     rmdir common/forge_talk 2>/dev/null || true
     echo 'rolled back R24; ~/.local/state/noobia/forge-talk/ kept'"
}

case "${1:-}" in preflight|verify|rollback) "$1" ;; install) install_ ;; *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;; esac
