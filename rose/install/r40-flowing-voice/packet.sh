#!/bin/bash
# R40: Rose's voice without pauses, on Syra, Argus and Nexus; and a YouTube page that no longer uses up its open files.
# Usage: packet.sh install|verify|rollback [syra|argus|nexus]...      (Tom, 2026-12-25: "install and make persistent, no need to wait")
# Builds on each machine (its own C library), keeps the program before it as NAME.pre-r40, and restarts only the voice workers,
# which are idle between two speeches. Rose's chat, window, media service and the JBL are not touched. Argus also needs ~/piper.
set -euo pipefail
cd "${NOOBIA:-/noobia}"
DO="${1:-}"; shift || true
SOURCES="rose/voice rose/hue/hue_client.c rose/hue/hue_client.h council/src council/include"
WORK='B=$(mktemp -d); trap "rm -rf \"$B\"" EXIT; tar xf - -C "$B"; cd "$B/rose/voice"; rm -f rose-voice rose-voice-worker; make rose-voice rose-voice-worker >/dev/null
L=$HOME/.local/libexec; pgrep -x rose-voice >/dev/null && { echo "she is speaking; try again"; exit 3; }
for F in rose-voice rose-voice-worker; do
  if [ $F = rose-voice ] && [ $N != Rose ]; then continue; fi
  [ -e $L/$F.pre-r40 ] || cp -p $L/$F $L/$F.pre-r40
  install -m 755 $F $L/$F.new; mv $L/$F.new $L/$F
done
systemctl --user restart rose-voice-worker@$N; sleep 1; systemctl --user is-active rose-voice-worker@$N; sha256sum $L/rose-voice*'
BACK='L=$HOME/.local/libexec; for F in rose-voice rose-voice-worker; do [ ! -e $L/$F.pre-r40 ] || { cp -p $L/$F.pre-r40 $L/$F.new; mv $L/$F.new $L/$F; }; done; systemctl --user restart rose-voice-worker@$N; echo "back on $N"'
LOOK='systemctl --user show rose-voice-worker@$N -p ActiveState,NRestarts; systemctl --user is-enabled rose-voice-worker@$N; test -x ~/piper/bin/piper-tts/piper && echo "$N has Piper"'
on() { # machine, script; the sources come on stdin
  case "$1" in
    syra)  ssh rose "export XDG_RUNTIME_DIR=/run/user/\$(id -u) N=Rose; set -eu; $2" ;;
    argus) ssh -o BatchMode=yes argus "export XDG_RUNTIME_DIR=/run/user/\$(id -u) N=Argus; set -eu; $2" ;;
    nexus) bash -c "export N=Aria; set -eu; $2" ;;
  esac
}
for M in ${@:-syra argus nexus}; do
  echo "== $M"
  case "$DO" in
    install)
      tar cf - --exclude=rose-voice --exclude=rose-voice-worker --exclude=__pycache__ $SOURCES | on "$M" "$WORK"
      if [ "$M" = syra ]; then
        # The page is read from the disk at every load, so it needs no restart; the browser gets it at its next start.
        tar cf - -C rose voice/rose_voice.c voice/voice_stage.c voice/voice_stage.h voice/voice_remote.c voice/voice_worker.c voice/README.md \
            chatbot/player.html chatbot/media_server.py | on syra 'cd /noobia/rose_tools; mkdir -p ~/.local/state/pre-r40
          [ -e ~/.local/state/pre-r40/files.tar ] || tar cf ~/.local/state/pre-r40/files.tar voice/*.c voice/*.h voice/README.md chatbot/player.html chatbot/media_server.py
          tar xf - --no-same-owner; sha256sum chatbot/player.html'
        sha256sum rose/chatbot/player.html
      fi ;;
    verify) on "$M" "$LOOK" < /dev/null ;;
    rollback)
      on "$M" "$BACK" < /dev/null
      [ "$M" != syra ] || on syra 'cd /noobia/rose_tools; tar xf ~/.local/state/pre-r40/files.tar' < /dev/null ;;
    *) echo "usage: packet.sh install|verify|rollback [syra|argus|nexus]..." >&2; exit 2 ;;
  esac
done
