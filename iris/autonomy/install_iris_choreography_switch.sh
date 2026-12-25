#!/bin/bash
# Candidate install packet for Iris's NanoPi NEO: NanoPi-local 3-state choreography switch, timer, numeric sense lender, and per-reading timestamps in iris_readers.py.
# DO NOT RUN install until peer-reviewed by Gwyn AND Iris explicitly says yes to installing these 4 files + restarting iris-senses.service once.
# Uses the pinned Iris SSH link (forge_talk.iris_ssh).
# Usage: install_iris_choreography_switch.sh preflight|install|verify|rollback
set -euo pipefail

REPO="${NOOBIA:-/noobia}"

F1="common/orchestra/choreography.py"
F2="iris/choreography/iris_sense_lend.py"
F3="iris/choreography/iris_choreography_switch.py"
F4="iris/senses/readers.py"

OLD_R="4970026255e3b4ddab14f02aa4d68ea7e291a9f7eed0a8fed4536fe2d5f6e159"
S1="$(sha256sum < "$REPO/$F1" | cut -c1-64)"
S2="$(sha256sum < "$REPO/$F2" | cut -c1-64)"
S3="$(sha256sum < "$REPO/$F3" | cut -c1-64)"
S4="$(sha256sum < "$REPO/$F4" | cut -c1-64)"

PRE="set -eu; export XDG_RUNTIME_DIR=/run/user/\$(id -u); O=/home/iris/iris-noobia/orchestra; T=/var/lib/noobia/tools; C=/home/iris/iris-noobia/choreography; R=/home/iris/noobia/iris_readers.py; OLD_R=$OLD_R; S1=$S1; S2=$S2; S3=$S3; S4=$S4; "

iris_ssh() {
  NOOBIA="$REPO" python3 -c '
import os, subprocess, sys
sys.path.insert(0, os.path.join(os.environ["NOOBIA"], "common/forge_talk"))
import forge_talk
raise SystemExit(subprocess.call(forge_talk.iris_ssh(sys.argv[1])))
' "$1"
}

case "${1:-}" in
  preflight)
    iris_ssh "$PRE"'
test ! -e "$O/choreography.py"
test ! -e "$O/iris_sense_lend.py"
test ! -e "$T/iris_choreography_switch.py"
test ! -e "$R.pre-choreo"
test -d "$T"
echo "$OLD_R  $R" | sha256sum -c >/dev/null
echo "iris: preflight ok (pinned ssh, clean slot, iris_readers.py matches expected hash)"'
    ;;
  install)
    "$0" preflight
    tar cf - -C "$REPO" "$F1" "$F2" "$F3" "$F4" \
      | iris_ssh "$PRE"'
n=$(mktemp -d)
trap "rm -rf \"$n\"" EXIT
tar xf - -C "$n"
echo "$S1  $n/common/orchestra/choreography.py" | sha256sum -c >/dev/null
echo "$S2  $n/iris/choreography/iris_sense_lend.py" | sha256sum -c >/dev/null
echo "$S3  $n/iris/choreography/iris_choreography_switch.py" | sha256sum -c >/dev/null
echo "$S4  $n/iris/senses/readers.py" | sha256sum -c >/dev/null
python3 -m py_compile "$n/common/orchestra/choreography.py" "$n/iris/choreography/iris_sense_lend.py" "$n/iris/choreography/iris_choreography_switch.py" "$n/iris/senses/readers.py"
install -d -m 755 "$O"
install -d -m 700 "$C"
cp -p "$R" "$R.pre-choreo"
install -m 644 "$n/iris/senses/readers.py" "$R.new"
mv "$R.new" "$R"
install -m 644 "$n/common/orchestra/choreography.py" "$O/choreography.py"
install -m 755 "$n/iris/choreography/iris_sense_lend.py" "$O/iris_sense_lend.py"
install -m 755 "$n/iris/choreography/iris_choreography_switch.py" "$T/iris_choreography_switch.py"
systemctl --user restart iris-senses.service
sleep 2
systemctl --user is-active iris-senses.service
echo "installed choreography switch on iris (state: off by default)"'
    ;;
  verify)
    iris_ssh "$PRE"'
echo "$S1  $O/choreography.py" | sha256sum -c >/dev/null
echo "$S2  $O/iris_sense_lend.py" | sha256sum -c >/dev/null
echo "$S3  $T/iris_choreography_switch.py" | sha256sum -c >/dev/null
echo "$S4  $R" | sha256sum -c >/dev/null
systemctl --user is-active iris-senses.service
echo "{\"action\": \"status\"}" | "$T/iris_choreography_switch.py"
echo "{\"action\": \"test_switch\"}" | "$T/iris_choreography_switch.py"
echo "verified choreography switch on iris"'
    ;;
  rollback)
    iris_ssh "$PRE"'
echo "$S4  $R" | sha256sum -c >/dev/null
test -e "$R.pre-choreo"
mv "$R.pre-choreo" "$R"
rm -f "$O/choreography.py" "$O/iris_sense_lend.py" "$T/iris_choreography_switch.py"
systemctl --user restart iris-senses.service
sleep 2
systemctl --user is-active iris-senses.service
echo "rolled back choreography switch on iris"'
    ;;
  *)
    echo "usage: $0 preflight|install|verify|rollback" >&2
    exit 2
    ;;
esac
