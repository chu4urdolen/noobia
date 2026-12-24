#!/bin/bash
# Install packet R16 for Rose on Syra: 4 December reflex-engine repairs (cause=reflex echo guard, closed stdin, process-group timeout kill,
# per-rule cooldown, bad-regex isolation). Restarts only rose-reflexd.service; never touches autonomy.disable or parked rose_reflex. No sudo.
#   rose/install/r16-reflex-repairs/packet.sh preflight|install|verify|rollback
set -eu
cd "${NOOBIA:-/noobia}"
OLD=02d9048e
TAG=pre-r16
CHANGED="common/autonomy/sense.py common/autonomy/reflex/engine.py rose_tools/reflex/rose_reflex.py rose_tools/reflex/reflexd.py rose_tools/reflex/test_rose_reflex.py"
NEW="common/autonomy/noob.py common/autonomy/contacts.py"
D=/noobia
here() { echo "$1" | sed "s#^rose_tools/#rose/#"; }
r() { timeout 60 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "export XDG_RUNTIME_DIR=/run/user/1000; cd $D; $*"; }
new() { for f in $CHANGED $NEW; do printf '%s  %s\n' "$(sha256sum < "$(here "$f")" | cut -c1-64)" "$f"; done; }
old() { for f in $CHANGED; do printf '%s  %s\n' "$(git show "$OLD:$(here "$f")" | sha256sum | cut -c1-64)" "$f"; done; }

preflight() {
  r "set -eu
     test \$(hostname) = syra
     echo '$(old)' | sha256sum -c --quiet
     for f in $NEW; do test ! -e \$f; done
     for f in $CHANGED; do test ! -e \$f.$TAG; done
     echo 'syra: files match Nov 29 baseline, ready for R16'"
}

install_() {
  preflight
  t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
  for f in $CHANGED $NEW; do mkdir -p "$t/$(dirname "$f")"; cp "$(here "$f")" "$t/$f"; done
  tar cf - -C "$t" $CHANGED $NEW | r "set -eu
     n=\$(mktemp -d); trap 'rm -rf \"\$n\"' EXIT
     tar xf - -C \$n
     echo '$(new)' > \$n/S
     (cd \$n && sha256sum -c --quiet S && python3 -m py_compile $CHANGED $NEW)
     cp -a common/autonomy/ranker.py common/autonomy/viewlog.py \$n/common/autonomy/
     NOOBIA=\$n NOOBIA_VIEWS_SINK=null python3 -c 'import sys, unittest; sys.path.insert(0, \"'\"\$n\"'/rose_tools/reflex\"); import test_rose_reflex as t
suite = unittest.TestSuite(unittest.defaultTestLoader.loadTestsFromTestCase(c) for c in (t.ValidationTests, t.LifecycleTests, t.RunnerTests, t.JournalTests))
res = unittest.TextTestRunner(verbosity=1).run(suite); sys.exit(0 if res.wasSuccessful() else 1)'
     for f in $CHANGED; do cp -p \$f \$f.$TAG; cat \$n/\$f > \$f; done
     for f in $NEW; do cp \$n/\$f \$f; done
     systemctl --user restart rose-reflexd.service
     sleep 1
     systemctl --user is-active rose-reflexd.service
     echo installed"
}

verify() {
  r "set -eu
     echo '$(new)' | sha256sum -c --quiet
     echo 'files match'
     systemctl --user is-active rose-reflexd.service
     test -e /home/rose/.config/rose-chat/autonomy.disable && echo 'autonomy: paused (untouched)' || echo 'autonomy: active (untouched)'
     test ! -e /noobia/rose_tools/calls/rose_reflex.sh && echo 'rose_reflex: still resting' || echo 'rose_reflex: open'"
}

rollback() {
  r "set -eu
     for f in $CHANGED; do mv \$f.$TAG \$f; done
     rm -f $NEW
     systemctl --user restart rose-reflexd.service
     sleep 1
     systemctl --user is-active rose-reflexd.service
     echo 'rolled back R16'"
}

case "${1:-}" in preflight|verify|rollback) "$1" ;; install) install_ ;; *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;; esac
