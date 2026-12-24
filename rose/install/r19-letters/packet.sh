#!/bin/bash
# Install packet R19 for Rose on Syra: Rose's private letters (rose_letters + shared letters_db.py).
# Requires journal_db.py (installed by R17). No service restart, no sudo, never touches autonomy.disable.
#   rose/install/r19-letters/packet.sh preflight|install|verify|rollback
set -eu
cd "${NOOBIA:-/noobia}"
NEW="common/autonomy/letters_db.py rose_tools/letters/rose_letters.py rose_tools/letters/test_rose_letters.py rose_tools/calls/rose_letters.sh rose_tools/calls/rose_letters.json"
D=/noobia
here() { echo "$1" | sed "s#^rose_tools/#rose/#"; }
r() { timeout 60 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "export XDG_RUNTIME_DIR=/run/user/1000; cd $D; $*"; }
sums() { for f in $NEW; do printf '%s  %s\n' "$(sha256sum < "$(here "$f")" | cut -c1-64)" "$f"; done; }

preflight() {
  r "set -eu
     test \$(hostname) = syra
     for f in $NEW; do test ! -e \$f; done
     echo 'syra: ready for R19 (rose_letters)'"
}

install_() {
  preflight
  t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
  for f in $NEW; do mkdir -p "$t/$(dirname "$f")"; cp -p "$(here "$f")" "$t/$f"; done
  cp -p common/autonomy/journal_db.py "$t/common/autonomy/journal_db.py"
  tar cf - -C "$t" $NEW common/autonomy/journal_db.py | r "set -eu
     n=\$(mktemp -d); trap 'rm -rf \"\$n\"' EXIT
     tar xf - -C \$n
     echo '$(sums)' > \$n/S
     (cd \$n && sha256sum -c --quiet S && python3 -m py_compile common/autonomy/letters_db.py rose_tools/letters/rose_letters.py rose_tools/letters/test_rose_letters.py)
     NOOBIA=\$n python3 -c 'import sys, unittest; sys.path.insert(0, \"'\"\$n\"'/rose_tools/letters\"); import test_rose_letters as t
suite = unittest.TestSuite(t.LettersTests(m) for m in (\"test_empty_list_does_not_create_db\", \"test_write_continue_rewrite_before_mark_and_remove\", \"test_keep_and_aloud_with_fake_speaker\", \"test_aloud_long_letter_returns_once_speaking_begins_and_catches_failure\", \"test_cli_json_protocol\"))
res = unittest.TextTestRunner(verbosity=1).run(suite); sys.exit(0 if res.wasSuccessful() else 1)'
     test -f common/autonomy/journal_db.py || install -m 664 \$n/common/autonomy/journal_db.py common/autonomy/journal_db.py
     mkdir -p rose_tools/letters
     install -m 664 \$n/common/autonomy/letters_db.py common/autonomy/letters_db.py
     install -m 664 \$n/rose_tools/letters/rose_letters.py \$n/rose_tools/letters/test_rose_letters.py rose_tools/letters/
     install -m 775 \$n/rose_tools/calls/rose_letters.sh rose_tools/calls/rose_letters.sh
     install -m 664 \$n/rose_tools/calls/rose_letters.json rose_tools/calls/rose_letters.json
     echo installed"
}

verify() {
  r "set -eu
     echo '$(sums)' | sha256sum -c --quiet
     echo 'files match'
     echo '{\"action\":\"list\",\"number\":null,\"text\":null,\"to\":null,\"from\":null,\"title\":null,\"part\":null,\"sure\":null}' | rose_tools/calls/rose_letters.sh
     rose_tools/chatbot/.venv/bin/python - <<'P'
import sys; sys.path.insert(0, '/noobia/rose_tools/chatbot')
from core import Tools
names = [d['name'] for d in Tools().definitions()]
assert 'rose_letters' in names, 'rose_letters not discovered'
print('rose_letters discovered; total tools:', len(names))
P"
}

rollback() {
  r "set -eu
     rm -f $NEW
     rmdir rose_tools/letters 2>/dev/null || true
     echo 'rolled back R19; ~/.local/state/rose-journal/letters.sqlite3 kept'"
}

case "${1:-}" in preflight|verify|rollback) "$1" ;; install) install_ ;; *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;; esac
