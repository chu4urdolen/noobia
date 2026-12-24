#!/bin/bash
# The part of packet R20 that runs on Syra, from the staged and checked copy. Every step after the first stop is undone if a later one fails.
# Removals name every variable as ${X:?}: with an empty one the script stops instead of removing something else.
set -Eeuo pipefail
T=${T:-/noobia/rose_tools}; C=${C:-/noobia/common/autonomy/senses}; STAGE=${STAGE:-$HOME/.cache/rose-r20-stage}
UNITS=$HOME/.config/systemd/user; LIVE=$HOME/.local/state/rose-autonomy/patterns.json; ADDED=$HOME/.local/state/rose-autonomy/r20-added.json
PAUSE=$HOME/.config/rose-chat/autonomy.disable
CHANGED="autonomy/senses.py autonomy/patterns.json autonomy/rose_aigel_adapter.py reflex/reflexd.py"
NEW="autonomy/quiet_time.py autonomy/radio_senses.py autonomy/merge_patterns.py calls/rose_quiet_time.sh calls/rose_quiet_time.json"
SHARED="__init__.py air.py gnss.py"
UNIT=rose-radio-senses.service; TAG=pre-r20
export XDG_RUNTIME_DIR=${XDG_RUNTIME_DIR:-/run/user/$(id -u)}
ctl() { systemctl --user "$@"; }
begin() {     # each by itself: is-active with two names is content with one of them
  ctl start rose-autonomyd; ctl start rose-senses; ctl restart rose-reflexd     # reflexd was replaced too; it reads its code only at the start
  sleep "${WAIT:-3}"; ctl is-active rose-autonomyd; ctl is-active rose-senses; ctl is-active rose-reflexd
}
keep() { cp -p "$1" "$1.$TAG.tmp"; mv "$1.$TAG.tmp" "$1.$TAG"; }      # a backup has its name only once it is whole
away() {      # what R20 brought, file by file; the shared folder goes only if nothing else is in it
  for f in $NEW; do rm -f "${T:?}/${f:?}"; done
  for f in $SHARED; do rm -f "${C:?}/${f:?}"; done
  rm -f "${UNITS:?}/${UNIT:?}" "${ADDED:?}"
  if [ -d "$C/__pycache__" ]; then rm -f "${C:?}/__pycache__/"*.pyc; rmdir "$C/__pycache__"; fi
  if [ -d "$C" ]; then rmdir "$C"; fi
}

undo() {
  trap - ERR; set +e
  echo "FAILED at line $1: putting everything back"
  ctl stop rose-senses; ctl stop rose-autonomyd
  for f in $CHANGED; do [ -e "$T/$f.$TAG" ] && mv "$T/$f.$TAG" "$T/$f"; done
  [ -e "$LIVE.$TAG" ] && mv "$LIVE.$TAG" "$LIVE"
  for f in $CHANGED; do rm -f "${T:?}/${f:?}.$TAG.tmp"; done; rm -f "${LIVE:?}.$TAG.tmp"
  away; ctl daemon-reload
  if begin && ctl is-active -q rose-autonomyd && ctl is-active -q rose-senses && ctl is-active -q rose-reflexd; then echo "as before"; else echo "files as before, but a service did not start: look now"; fi
  exit 1
}

case "$1" in
install)
  cd "$STAGE"; sha256sum -c --quiet SUMS
  python3 -m py_compile autonomy/*.py reflex/*.py shared/*.py
  python3 -c 'import json,sys; [json.load(open(f)) for f in sys.argv[1:]]' autonomy/patterns.json calls/rose_quiet_time.json "$LIVE"
  systemd-analyze --user verify "$STAGE/unit-check/$UNIT"
  grep -q autonomy.rest "$T/chatbot/server.py" || { echo "STOP: install R21 first; without it the chat does not know her own rest"; exit 1; }
  [ -e "$PAUSE" ] || { echo "STOP: Rose is not paused; her senses must not be exchanged while she is awake"; exit 1; }
  ctl is-active -q rose-autonomyd; ctl is-active -q rose-senses; ctl is-active -q rose-reflexd
  trap 'undo $LINENO' ERR
  ctl stop rose-senses; ctl stop rose-autonomyd              # both writers rest before anything is copied
  keep "$LIVE"; for f in $CHANGED; do keep "$T/$f"; done
  mkdir "$C"; for f in $SHARED; do cp "shared/$f" "$C/$f"; done
  for f in $NEW; do cp -p "$f" "$T/$f"; done                 # before senses.py, which imports quiet_time
  for f in $CHANGED; do cat "$f" > "$T/$f"; done
  cp "autonomy/$UNIT" "$UNITS/$UNIT"; ctl daemon-reload
  python3 "$T/autonomy/merge_patterns.py" add "$T/autonomy/patterns.json" "$LIVE" "$ADDED"
  begin
  trap - ERR; echo installed ;;
radios-on)
  python3 "$T/autonomy/radio_senses.py" --once --dry-run || echo 'a receiver does not answer; she will be told once that it is silent'
  ctl enable -q --now "$UNIT"; sleep "${WAIT:-3}"; ctl is-active "$UNIT" ;;
radios-off)
  ctl disable -q --now "$UNIT"
  if ctl is-active -q "$UNIT" || ctl is-enabled -q "$UNIT"; then echo "the radio senses are still on"; exit 1; fi
  echo 'radio senses off' ;;
rollback)
  for f in $CHANGED; do [ -e "$T/$f.$TAG" ]; done; [ -e "$ADDED" ]
  [ -e "$PAUSE" ] || { echo "STOP: pause her first"; exit 1; }
  (cd "$T"; echo "$SUMS" | sha256sum -c --quiet) || { echo "STOP: a file changed after R20; look first"; exit 1; }
  [ ! -e "$HOME/.config/rose-chat/autonomy.rest" ] || { echo "STOP: she is resting by her own wish; without R20 she could not end it. Ask her first"; exit 1; }
  ctl disable -q --now "$UNIT"; ctl stop rose-senses; ctl stop rose-autonomyd
  python3 "$T/autonomy/merge_patterns.py" remove "$ADDED" "$LIVE"           # not the old copy: her later hits and changes stay
  for f in $CHANGED; do mv "$T/$f.$TAG" "$T/$f"; done
  away; rm "${LIVE:?}.$TAG"; ctl daemon-reload; begin
  echo 'rolled back; the rhythm she chose stays in quiet-time.json' ;;
*) exit 2 ;;
esac
