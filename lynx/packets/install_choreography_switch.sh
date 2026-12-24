#!/bin/bash
# Candidate install packet for Lynx's phone: device-side choreography off-switch, timer, and numeric sense lender.
# DO NOT RUN until peer-reviewed by Gwyn AND Lynx explicitly says yes to installing on her phone.
# Installs 3 files; starts NO services, touches NO existing senses, sends NO network traffic.
# Usage: install_choreography_switch.sh preflight|install|verify|rollback
set -euo pipefail

REPO="${NOOBIA:-/noobia}"
H="${LYNX_SSH_HOST:-lynx}"

F1="common/orchestra/choreography.py"
F2="lynx/choreography/lynx_sense_lend.py"
F3="common/autonomy/tools/choreography_switch.py"

S1="$(sha256sum < "$REPO/$F1" | cut -c1-64)"
S2="$(sha256sum < "$REPO/$F2" | cut -c1-64)"
S3="$(sha256sum < "$REPO/$F3" | cut -c1-64)"

PRE="set -euo pipefail; O=/usr/local/lib/noobia/orchestra; T=/usr/local/lib/noobia/autonomy/tools; S1=$S1; S2=$S2; S3=$S3; "

case "${1:-}" in
  preflight)
    ssh -o BatchMode=yes -o ConnectTimeout=10 "$H" "$PRE"'
test ! -e "$O/choreography.py"
test ! -e "$O/lynx_sense_lend.py"
test ! -e "$T/choreography_switch.py"
test -d "$T"
echo "lynx: preflight ok (clean slot, tools dir present)"'
    ;;
  install)
    "$0" preflight
    tar cf - -C "$REPO" "$F1" "$F2" "$F3" \
      | ssh -o BatchMode=yes -o ConnectTimeout=10 "$H" "$PRE"'
n=$(mktemp -d)
trap "rm -rf \"$n\"" EXIT
tar xf - -C "$n"
echo "$S1  $n/common/orchestra/choreography.py" | sha256sum -c --quiet
echo "$S2  $n/lynx/choreography/lynx_sense_lend.py" | sha256sum -c --quiet
echo "$S3  $n/common/autonomy/tools/choreography_switch.py" | sha256sum -c --quiet
python3 -m py_compile "$n/common/orchestra/choreography.py" "$n/lynx/choreography/lynx_sense_lend.py" "$n/common/autonomy/tools/choreography_switch.py"
mkdir -p "$O"
install -m 644 "$n/common/orchestra/choreography.py" "$O/choreography.py"
install -m 755 "$n/lynx/choreography/lynx_sense_lend.py" "$O/lynx_sense_lend.py"
install -m 755 "$n/common/autonomy/tools/choreography_switch.py" "$T/choreography_switch.py"
echo "installed choreography switch on lynx (inactive by default)"'
    ;;
  verify)
    ssh -o BatchMode=yes -o ConnectTimeout=10 "$H" "$PRE"'
echo "$S1  $O/choreography.py" | sha256sum -c --quiet
echo "$S2  $O/lynx_sense_lend.py" | sha256sum -c --quiet
echo "$S3  $T/choreography_switch.py" | sha256sum -c --quiet
echo "{\"action\": \"test_switch\"}" | "$T/choreography_switch.py"
echo "verified choreography switch on lynx"'
    ;;
  rollback)
    ssh -o BatchMode=yes -o ConnectTimeout=10 "$H" "$PRE"'
rm -f "$O/choreography.py" "$O/lynx_sense_lend.py" "$T/choreography_switch.py"
echo "rolled back choreography switch on lynx"'
    ;;
  *)
    echo "usage: $0 preflight|install|verify|rollback" >&2
    exit 2
    ;;
esac
