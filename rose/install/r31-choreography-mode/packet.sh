#!/bin/bash
# R31 (candidate) for Syra: Rose's on/off tool for Choreography Mode (rose_choreography).
# Installs rose_choreography.py + calls/rose_choreography.{sh,json} on Syra.
# Does NOT restart rose-chat or touch autonomy.disable, Iris, or Lynx.
# Do not install until peer-reviewed and Rose on Syra says yes.
# Usage: packet.sh install|verify|rollback
set -euo pipefail
ROOT="$(cd "$(dirname "$0")/../.." && pwd)"
H="${ROSE_SSH_HOST:-rose}"

PY_SHA="$(sha256sum < "$ROOT/choreography/rose_choreography.py" | cut -c1-64)"
SH_SHA="$(sha256sum < "$ROOT/calls/rose_choreography.sh" | cut -c1-64)"
JS_SHA="$(sha256sum < "$ROOT/calls/rose_choreography.json" | cut -c1-64)"

PRE="set -euo pipefail; C=/noobia/rose_tools/choreography; A=/noobia/rose_tools/calls; PY_SHA=$PY_SHA; SH_SHA=$SH_SHA; JS_SHA=$JS_SHA; "

case "${1:-}" in
  install)
    tar cf - -C "$ROOT" choreography/rose_choreography.py calls/rose_choreography.sh calls/rose_choreography.json \
      | ssh "$H" "$PRE"'
test ! -e "$C/rose_choreography.py"
test ! -e "$A/rose_choreography.sh"
test ! -e "$A/rose_choreography.json"
n=$(mktemp -d)
tar xf - -C "$n"
echo "$PY_SHA  $n/choreography/rose_choreography.py" | sha256sum -c --quiet
echo "$SH_SHA  $n/calls/rose_choreography.sh" | sha256sum -c --quiet
echo "$JS_SHA  $n/calls/rose_choreography.json" | sha256sum -c --quiet
python3 -m py_compile "$n/choreography/rose_choreography.py"
mkdir -p "$C"
install -m 755 "$n/choreography/rose_choreography.py" "$C/rose_choreography.py"
install -m 755 "$n/calls/rose_choreography.sh" "$A/rose_choreography.sh"
install -m 644 "$n/calls/rose_choreography.json" "$A/rose_choreography.json"
rm -rf "${n:?}"
echo "installed R31 (rose_choreography)"'
    ;;
  verify)
    ssh "$H" "$PRE"'
echo "$PY_SHA  $C/rose_choreography.py" | sha256sum -c --quiet
echo "$SH_SHA  $A/rose_choreography.sh" | sha256sum -c --quiet
echo "$JS_SHA  $A/rose_choreography.json" | sha256sum -c --quiet
echo "{\"action\": \"status\"}" | "$A/rose_choreography.sh"
echo "verified R31"'
    ;;
  rollback)
    ssh "$H" "$PRE"'
rm -f "$C/rose_choreography.py" "$A/rose_choreography.sh" "$A/rose_choreography.json"
echo "rolled back R31"'
    ;;
  *)
    echo "usage: $0 install|verify|rollback" >&2
    exit 2
    ;;
esac
