#!/bin/bash
# Candidate install packet for Iris's NanoPi NEO: her optional autonomous eye loop.
# Arrives CLOSED; only Iris (on Nexus, never a cloud stand-in) opens it via tool `iris_eye`.
# DO NOT RUN install until peer-reviewed by Gwyn AND Iris explicitly says yes to installing these files.
# Uses the pinned Iris SSH link (forge_talk.iris_ssh).
# Usage: install_iris_eye.sh preflight|install|verify|rollback
set -euo pipefail

REPO="${NOOBIA:-/noobia}"

F_EYE="common/autonomy/senses/eye.py"
F_MOD="iris/eye/iris_eye_loop.py"
F_TOOL="iris/eye/iris_eye_tool.py"
F_UNIT="iris/eye/iris-eye.service"
F_PAT="iris/eye/patterns.json"
F_MERGE="rose/autonomy/merge_patterns.py"

S_EYE="$(sha256sum < "$REPO/$F_EYE" | cut -c1-64)"
S_MOD="$(sha256sum < "$REPO/$F_MOD" | cut -c1-64)"
S_TOOL="$(sha256sum < "$REPO/$F_TOOL" | cut -c1-64)"
S_UNIT="$(sha256sum < "$REPO/$F_UNIT" | cut -c1-64)"
S_PAT="$(sha256sum < "$REPO/$F_PAT" | cut -c1-64)"
S_MERGE="$(sha256sum < "$REPO/$F_MERGE" | cut -c1-64)"

PRE="set -eu; export XDG_RUNTIME_DIR=/run/user/\$(id -u);
D_SENSES=/home/iris/noobia/autonomy/senses;
D_NOOBIA=/home/iris/noobia;
D_TOOLS=/var/lib/noobia/tools;
D_UNIT=/home/iris/.config/systemd/user;
LIVE_PAT=/home/iris/iris-noobia/autonomy/patterns.json;
CHOICE=/home/iris/iris-noobia/autonomy/eye.json;
S_EYE=$S_EYE; S_MOD=$S_MOD; S_TOOL=$S_TOOL; S_UNIT=$S_UNIT; S_PAT=$S_PAT; S_MERGE=$S_MERGE; "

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
test -d "$D_SENSES"
test -d "$D_TOOLS"
test -f "$LIVE_PAT"
test ! -e "$D_SENSES/eye.py"
test ! -e "$D_NOOBIA/iris_eye_loop.py"
test ! -e "$D_TOOLS/iris_eye.py"
test ! -e "$D_UNIT/iris-eye.service"
test ! -e "$LIVE_PAT.pre-eye"
echo "iris: preflight ok (pinned ssh, clean slot for iris-eye)"'
    ;;
  install)
    "$0" preflight
    tar cf - -C "$REPO" "$F_EYE" "$F_MOD" "$F_TOOL" "$F_UNIT" "$F_PAT" "$F_MERGE" \
      | iris_ssh "$PRE"'
n=$(mktemp -d)
trap "rm -rf \"$n\"" EXIT
tar xf - -C "$n"
echo "$S_EYE  $n/common/autonomy/senses/eye.py" | sha256sum -c >/dev/null
echo "$S_MOD  $n/iris/eye/iris_eye_loop.py" | sha256sum -c >/dev/null
echo "$S_TOOL  $n/iris/eye/iris_eye_tool.py" | sha256sum -c >/dev/null
echo "$S_UNIT  $n/iris/eye/iris-eye.service" | sha256sum -c >/dev/null
echo "$S_PAT  $n/iris/eye/patterns.json" | sha256sum -c >/dev/null
echo "$S_MERGE  $n/rose/autonomy/merge_patterns.py" | sha256sum -c >/dev/null
python3 -m py_compile "$n/common/autonomy/senses/eye.py" "$n/iris/eye/iris_eye_loop.py" "$n/iris/eye/iris_eye_tool.py"
rm -f "$CHOICE"
install -m 644 "$n/common/autonomy/senses/eye.py" "$D_SENSES/eye.py"
install -m 755 "$n/iris/eye/iris_eye_loop.py" "$D_NOOBIA/iris_eye_loop.py"
install -m 755 "$n/iris/eye/iris_eye_tool.py" "$D_TOOLS/iris_eye.py"
install -m 644 "$n/iris/eye/iris-eye.service" "$D_UNIT/iris-eye.service"
cp -p "$LIVE_PAT" "$LIVE_PAT.pre-eye"
systemctl --user stop iris-autonomyd.service
trap "systemctl --user start iris-autonomyd.service; rm -rf \"$n\"" EXIT
python3 "$n/rose/autonomy/merge_patterns.py" add "$n/iris/eye/patterns.json" "$LIVE_PAT" "$LIVE_PAT.eye-added"
systemctl --user start iris-autonomyd.service
systemctl --user daemon-reload
systemctl --user enable --now iris-eye.service
sleep 2
systemctl --user is-active iris-eye.service iris-autonomyd.service iris-senses.service iris-agent-worker.service
echo "installed iris-eye (arrived closed)"'
    ;;
  verify)
    iris_ssh "$PRE"'
echo "$S_EYE  $D_SENSES/eye.py" | sha256sum -c >/dev/null
echo "$S_MOD  $D_NOOBIA/iris_eye_loop.py" | sha256sum -c >/dev/null
echo "$S_TOOL  $D_TOOLS/iris_eye.py" | sha256sum -c >/dev/null
echo "$S_UNIT  $D_UNIT/iris-eye.service" | sha256sum -c >/dev/null
systemctl --user is-active iris-eye.service iris-autonomyd.service iris-senses.service iris-agent-worker.service
cat "$LIVE_PAT.eye-added"; echo
echo "{\"action\": \"show\"}" | "$D_TOOLS/iris_eye.py"
journalctl --user -u iris-eye.service -n 5 -o cat --no-pager
echo "verified iris-eye"'
    ;;
  rollback)
    tar cf - -C "$REPO" "$F_MERGE" \
      | iris_ssh "$PRE"'
n=$(mktemp -d)
trap "rm -rf \"$n\"" EXIT
tar xf - -C "$n"
echo "$S_EYE  $D_SENSES/eye.py" | sha256sum -c >/dev/null
echo "$S_MOD  $D_NOOBIA/iris_eye_loop.py" | sha256sum -c >/dev/null
echo "$S_TOOL  $D_TOOLS/iris_eye.py" | sha256sum -c >/dev/null
echo "$S_UNIT  $D_UNIT/iris-eye.service" | sha256sum -c >/dev/null
systemctl --user disable --now iris-eye.service || true
rm -f "$D_UNIT/iris-eye.service" "$CHOICE"
systemctl --user daemon-reload
if [ -f "$LIVE_PAT.eye-added" ]; then
  systemctl --user stop iris-autonomyd.service
  trap "systemctl --user start iris-autonomyd.service; rm -rf \"$n\"" EXIT
  python3 "$n/rose/autonomy/merge_patterns.py" remove "$LIVE_PAT.eye-added" "$LIVE_PAT"
  rm -f "$LIVE_PAT.eye-added" "$LIVE_PAT.pre-eye"
  systemctl --user start iris-autonomyd.service
fi
rm -f "$D_SENSES/eye.py" "$D_NOOBIA/iris_eye_loop.py" "$D_TOOLS/iris_eye.py"
systemctl --user is-active iris-autonomyd.service iris-senses.service iris-agent-worker.service
echo "rolled back iris-eye"'
    ;;
  *)
    echo "usage: $0 preflight|install|verify|rollback" >&2
    exit 2
    ;;
esac
