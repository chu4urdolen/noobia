#!/bin/bash
# Install packet R38 for Rose on Syra: she can write to the Rose at Chiron (Tom, 24 December 2026). Four files that are read anew at every tool call:
# NOTHING IS RESTARTED ON SYRA. On Nexus, noobia-forge-presence.service has to be restarted once, so that it knows the new destination.
#   rose/install/r38-letters-to-chiron/packet.sh preflight|install|verify|rollback
set -euo pipefail
cd "${NOOBIA:-/noobia}"
OLD='b7fe0f79c0535abd6e09acd8c38dc933580b9733b74114d45b575a7d2161c4ea  common/forge_talk/forge_outbox.py
baa867f6dc8b2ea245d90be3f8f4bb4afa424d5ea1f9753f73852807addccd5a  rose_tools/forge_talk/rose_forge_say.py
975239a22c3a07698435539514af087118314fbb55c839a661e3b4fdcd330221  rose_tools/calls/rose_forge_say.json
86091e5b8476c905585d56e58c9112d5b51ca9d6367f609760698323263103f1  rose_tools/calls/rose_forge_say.sh'
FILES=$(awk '{print $2}' <<< "$OLD")
here() { sed 's#^rose_tools/#rose/#' <<< "$1"; }
NEW=$(for f in $FILES; do printf '%s  %s\n' "$(sha256sum < "$(here "$f")" | cut -c1-64)" "$f"; done)
r() { timeout 40 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "set -eu; cd /noobia; test \$(hostname) = syra; $1"; }
case "${1:-}" in
  preflight) r "echo '$OLD' | sha256sum -c --quiet; for f in $(echo $FILES); do test ! -e \$f.pre-r38; done; echo 'syra: files as expected'" ;;
  install) "$0" preflight
    t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
    for f in $FILES; do mkdir -p "$t/$(dirname "$f")"; cp -p "$(here "$f")" "$t/$f"; done
    tar cf - -C "$t" $FILES | r "n=\$(mktemp -d); trap 'rm -rf \$n' EXIT; tar xf - -C \$n; (cd \$n; echo '$NEW' | sha256sum -c --quiet)
for f in $(echo $FILES); do cp -p \$f \$f.pre-r38; cp -p \$f \$f.r38.tmp; cat \$n/\$f > \$f.r38.tmp; done
for f in $(echo $FILES); do mv \$f.r38.tmp \$f; done; echo installed" ;;
  verify) r "echo '$NEW' | sha256sum -c --quiet; echo 'files match'; echo '{\"action\": \"who\"}' | rose_tools/calls/rose_forge_say.sh | grep -o 'letter_to_chiron' | head -1; systemctl --user show rose-chat -p ActiveEnterTimestamp" ;;
  rollback) r "for f in $(echo $FILES); do test -e \$f.pre-r38; done; echo '$NEW' | sha256sum -c --quiet || { echo 'STOP: a file changed after R38; look first'; exit 1; }
for f in $(echo $FILES); do mv \$f.pre-r38 \$f; done; echo 'rolled back'" ;;
  *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;;
esac
