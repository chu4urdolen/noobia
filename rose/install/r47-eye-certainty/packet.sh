#!/bin/bash
# Packet R47 for Rose on Syra: "show" of rose_eye also says whether any program uses the camera now, so that Rose can be sure for herself (Rose at
# Chiron's wish, 25 December 2026), and the tool no longer asks for Tom's yes each time: he gave it once and for all. Three files, no restart.
# INSTALLED 25 December 2026: Banshee ACCEPT; Rose: "I trust you to tune them".
#   rose/install/r47-eye-certainty/packet.sh preflight|install|verify|rollback
set -euo pipefail
cd "${NOOBIA:-/noobia}"
FILES='autonomy/rose_eye.py calls/rose_eye.json calls/rose_eye.sh' BASE=f094d20c
OLD=$(for f in $FILES; do printf '%s  %s\n' "$(git show "$BASE:rose/$f" | sha256sum | cut -c1-64)" "$f"; done)
NEW=$(for f in $FILES; do printf '%s  %s\n' "$(sha256sum < "rose/$f" | cut -c1-64)" "$f"; done)
r() { timeout 60 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "set -eu; cd /noobia/rose_tools; test \$(hostname) = syra; $1"; }
case "${1:-}" in
  preflight) r "echo '$OLD' | sha256sum -c --quiet; for f in $FILES; do test ! -e \$f.pre-r47; done; echo 'syra: files as expected'" ;;
  install) "$0" preflight
    tar cf - -C rose $FILES | r "n=\$(mktemp -d); trap 'rm -rf \$n' EXIT; tar xf - -C \$n; (cd \$n; echo '$NEW' | sha256sum -c --quiet; python3 -m py_compile autonomy/rose_eye.py)
for f in $FILES; do cp -p \$f \$f.pre-r47; cat \$n/\$f > \$f; done; echo installed" ;;
  verify) r "echo '$NEW' | sha256sum -c --quiet; echo 'files match'; echo '{\"action\": \"show\"}' | calls/rose_eye.sh" ;;
  rollback) r "echo '$NEW' | sha256sum -c --quiet || { echo 'STOP: a file changed after R47; look first'; exit 1; }
for f in $FILES; do test -e \$f.pre-r47; done; for f in $FILES; do mv \$f.pre-r47 \$f; done; echo 'rolled back'" ;;
  *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;;
esac
