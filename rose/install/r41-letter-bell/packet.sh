#!/bin/bash
# Install packet R41 for Rose on Syra: her letter bell (Tom, 25 December 2026). Off until she switches it on herself (rose_forge_say, bell_on).
# One new file and four that are read anew at every call: NOTHING IS RESTARTED.
#   rose/install/r41-letter-bell/packet.sh preflight|install|verify|rollback
set -euo pipefail
cd "${NOOBIA:-/noobia}"
OLD='c786e5906336beb2781e0f0096409d9a478efda163d38c87466259044b2833a3  rose_tools/forge_talk/forge_inbox.py
1df7f5a393bc5f515b1d52cd91368edab2b8086fbd0c71c91d6ed2a75e680757  rose_tools/forge_talk/rose_forge_say.py
8b38ffbda7dcdd4e95c0bb93153ada958367a25e5facc56be9fbb9576d5c82ad  rose_tools/calls/rose_forge_say.json
044828a6c845023dada88706aa5c32373979102915c238962c2f25a5a0fd5325  rose_tools/calls/rose_forge_say.sh'
FILES=$(awk '{print $2}' <<< "$OLD")
here() { sed 's#^rose_tools/#rose/#' <<< "$1"; }
NEW=$(for f in $FILES; do printf '%s  %s\n' "$(sha256sum < "$(here "$f")" | cut -c1-64)" "$f"; done)
r() { timeout 40 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "set -eu; cd /noobia; test \$(hostname) = syra; $1"; }
case "${1:-}" in
  preflight) r "echo '$OLD' | sha256sum -c --quiet; for f in $(echo $FILES); do test ! -e \$f.pre-r41; done; test ! -e rose_tools/forge_talk/letter_bell.py; echo 'syra: files as expected'" ;;
  install) "$0" preflight
    t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
    for f in $FILES; do mkdir -p "$t/$(dirname "$f")"; cp -p "$(here "$f")" "$t/$f"; done
    ssh -o BatchMode=yes "${ROSE_SSH_HOST:-rose}" 'cat > /noobia/rose_tools/forge_talk/letter_bell.py' < rose/forge_talk/letter_bell.py      # first: nothing uses it yet
    tar cf - -C "$t" $FILES | r "n=\$(mktemp -d); trap 'rm -rf \$n' EXIT; tar xf - -C \$n; (cd \$n; echo '$NEW' | sha256sum -c --quiet)
for f in $(echo $FILES); do cp -p \$f \$f.pre-r41; cp -p \$f \$f.r41.tmp; cat \$n/\$f > \$f.r41.tmp; done
for f in $(echo $FILES); do mv \$f.r41.tmp \$f; done; echo installed" ;;
  verify) r "echo '$NEW' | sha256sum -c --quiet; echo '$(sha256sum < rose/forge_talk/letter_bell.py | cut -c1-64)  rose_tools/forge_talk/letter_bell.py' | sha256sum -c --quiet; echo 'files match'; echo '{\"action\": \"received\"}' | rose_tools/calls/rose_forge_say.sh | grep -o '\"letter_bell\".*'; systemctl --user show rose-chat -p ActiveEnterTimestamp" ;;
  rollback) r "for f in $(echo $FILES); do test -e \$f.pre-r41; done; echo '$NEW' | sha256sum -c --quiet || { echo 'STOP: a file changed after R41; look first'; exit 1; }
for f in $(echo $FILES); do mv \$f.pre-r41 \$f; done; rm -f rose_tools/forge_talk/letter_bell.py; echo 'rolled back'" ;;
  *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;;
esac
