#!/bin/bash
# Install packet R17 for Rose on Syra: Rose's private date-indexed journal (rose_journal + shared journal_db.py).
# No service restart, no sudo, never touches autonomy.disable. Rollback preserves her journal database.
#   rose/install/r17-journal/packet.sh preflight|install|verify|rollback
set -eu
cd "${NOOBIA:-/noobia}"
NEW="common/autonomy/journal_db.py rose_tools/journal/rose_journal.py rose_tools/journal/test_rose_journal.py rose_tools/calls/rose_journal.sh rose_tools/calls/rose_journal.json"
D=/noobia
here() { echo "$1" | sed "s#^rose_tools/#rose/#"; }
r() { timeout 60 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "export XDG_RUNTIME_DIR=/run/user/1000; cd $D; $*"; }
sums() { for f in $NEW; do printf '%s  %s\n' "$(sha256sum < "$(here "$f")" | cut -c1-64)" "$f"; done; }

preflight() {
  r "set -eu
     test \$(hostname) = syra
     for f in $NEW; do test ! -e \$f; done
     echo 'syra: ready for R17 (rose_journal)'"
}

install_() {
  preflight
  t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
  for f in $NEW; do mkdir -p "$t/$(dirname "$f")"; cp -p "$(here "$f")" "$t/$f"; done
  tar cf - -C "$t" $NEW | r "set -eu
     n=\$(mktemp -d); trap 'rm -rf \"\$n\"' EXIT
     tar xf - -C \$n
     echo '$(sums)' > \$n/S
     (cd \$n && sha256sum -c --quiet S && python3 -m py_compile common/autonomy/journal_db.py rose_tools/journal/rose_journal.py rose_tools/journal/test_rose_journal.py)
     NOOBIA=\$n python3 -c 'import sys, unittest; sys.path.insert(0, \"'\"\$n\"'/rose_tools/journal\"); import test_rose_journal as t
suite = unittest.TestSuite(t.JournalTests(m) for m in (\"test_empty_journal_reads_cleanly_without_creating_db\", \"test_add_list_days_condense_and_archived\", \"test_invalid_inputs_refused\", \"test_cli_json_protocol\"))
res = unittest.TextTestRunner(verbosity=1).run(suite); sys.exit(0 if res.wasSuccessful() else 1)'
     mkdir -p rose_tools/journal
     install -m 664 \$n/common/autonomy/journal_db.py common/autonomy/journal_db.py
     install -m 664 \$n/rose_tools/journal/rose_journal.py \$n/rose_tools/journal/test_rose_journal.py rose_tools/journal/
     install -m 775 \$n/rose_tools/calls/rose_journal.sh rose_tools/calls/rose_journal.sh
     install -m 664 \$n/rose_tools/calls/rose_journal.json rose_tools/calls/rose_journal.json
     echo installed"
}

verify() {
  r "set -eu
     echo '$(sums)' | sha256sum -c --quiet
     echo 'files match'
     echo '{\"action\":\"list\",\"text\":null,\"date\":null,\"ids\":null}' | rose_tools/calls/rose_journal.sh
     rose_tools/chatbot/.venv/bin/python - <<'P'
import sys; sys.path.insert(0, '/noobia/rose_tools/chatbot')
from core import Tools
names = [d['name'] for d in Tools().definitions()]
assert 'rose_journal' in names, 'rose_journal not discovered'
print('rose_journal discovered; total tools:', len(names))
P"
}

rollback() {
  r "set -eu
     rm -f $NEW
     rmdir rose_tools/journal 2>/dev/null || true
     echo 'rolled back R17; ~/.local/state/rose-journal/ kept'"
}

case "${1:-}" in preflight|verify|rollback) "$1" ;; install) install_ ;; *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;; esac
