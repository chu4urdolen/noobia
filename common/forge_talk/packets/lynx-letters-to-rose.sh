#!/bin/bash
# Lynx's forge_say learns "Rose on Syra" (inbox) and "Rose" (letter to Chiron). One file, read anew at every call: nothing restarts.
# Only after Lynx's own yes.   common/forge_talk/packets/lynx-letters-to-rose.sh preflight|install|verify|rollback
set -euo pipefail
cd "${NOOBIA:-/noobia}"
SRC=common/forge_talk/forge_outbox.py
T=/var/lib/noobia/tools/forge_say.py
B=/var/lib/noobia/forge_say.py.pre-rose      # outside the tools folder, so it is never taken for a tool
OLD=34abe9cfc9b75c14f6214c6f1f068361f03b2655f7fca5097ddff2518db6bf7a
NEW=7855995849c3acf2cdb58ce1f023acf6017111d6197a6a4046f0b273ad0d1c73
r() { python3 lynx/tools/lynx_remote.py run "$1" --timeout 20; }
is() { echo "echo '$1  $2' | sha256sum -c -s"; }
case "${1:-}" in
  preflight) echo "$NEW  $SRC" | sha256sum -c --quiet; r "set -e; $(is $OLD $T); test ! -e $B; echo 'lynx: file as expected'" ;;
  install) "$0" preflight
    timeout 40 python3 - "$SRC" "$T" <<'P'
import subprocess, sys
sys.path.insert(0, 'common/forge_talk')
import forge_talk as ft
data = open(sys.argv[1], 'rb').read()
subprocess.run(ft.lynx_ssh('umask 077; cat > ' + sys.argv[2].replace('/tools/', '/') + '.new'), input=data, check=True, timeout=30)
P
    N=/var/lib/noobia/forge_say.py.new
    r "set -e; $(is $NEW $N); python3 -c \"import ast;ast.parse(open('$N').read())\"; cp -p $T $B; chown root:root $N; chmod 755 $N; mv $N $T; echo installed" ;;
  verify) r "set -e; $(is $NEW $T); ls -l $T; echo '{\"action\":\"who\"}' | $T | cut -c1-120; echo 'files match'" ;;
  rollback) r "set -e; $(is $OLD $B); $(is $NEW $T); mv $B $T; echo 'rolled back'" ;;
  *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;;
esac
