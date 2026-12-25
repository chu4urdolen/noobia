#!/bin/bash
# Install packet R39 for Rose on Syra: what others lend her during a choreography she can feel for a moment and does not keep (Lynx's wish, Tom).
# Also (25 December 2026): a letter that a cloud stand-in writes for her says so, and a stand-in cannot choose her letter bell or her letters' way.
# Lent lines stay in memory (tmpfs), at most 60 seconds, beside a turn she is having anyway, only for her mind at home. Nobody lends anything yet.
# RESTARTS ROSE-CHAT AND HER WINDOW: only after Tom's yes at that moment (see 24 December, 23:11 and 23:14). The open conversation stays.
#   rose/install/r39-lent-for-the-moment/packet.sh preflight|install|verify|rollback
set -euo pipefail
cd "${NOOBIA:-/noobia}"
OLD=5a0a7db2a9fb320bfda76b8c7469846ffac9c3b218d06a19d24e9b4cf0986a33      # R37 with the two repairs of 25 December (7a3b7e20, 44914a2f)
OLD_SAY=e17a0325b10e562eaf19815a611837edca4cfacd9a318c7409f3e3a67886f045  # R41
SAY="rose_tools/forge_talk/rose_forge_say.py"
CHANGED="rose_tools/chatbot/core.py $SAY"
NEW="rose_tools/chatbot/lent.py"
here() { sed "s#rose_tools/#rose/#g" <<< "$1"; }
sums() { for f in $CHANGED $NEW; do printf "%s  %s\n" "$(sha256sum < "$(here $f)" | cut -c1-64)" "$f"; done; }
r() { timeout 90 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "CHANGED='$CHANGED' NEW='$NEW' SUMS='$(sums)' bash -c '$REMOTE
$1'"; }
REMOTE='set -Eeuo pipefail; export XDG_RUNTIME_DIR=/run/user/1000; TAG=pre-r39; T=/noobia; cd $T
PAUSE=/home/rose/.config/rose-chat/autonomy.disable
idle() { test -e $PAUSE || { echo "STOP: the ordinary pause is not there"; exit 1; }; python3 - <<P
import json, socket
s = socket.socket(socket.AF_UNIX); s.settimeout(5); s.connect("/run/user/1000/rose-chat.sock"); s.sendall(b"{\"type\": \"inbox_status\"}\n")
d = json.loads(s.makefile().readline())
mic = json.load(open("/home/rose/.config/rose-chat/settings.json"))["mic_enabled"]
raise SystemExit("STOP: she is in the middle of something, awake by herself, or the microphone is on" if d["busy"] or mic or d.get("autonomy_paused") is not True else 0)
P
}
begin() { systemctl --user restart rose-chat; sleep 3; systemctl --user restart rose-chat-gui; sleep 3; systemctl --user is-active rose-chat; systemctl --user is-active rose-chat-gui; }
back() { for f in $CHANGED; do if [ -e $f.$TAG ]; then mv $f.$TAG $f; fi; rm -f ${T:?}/${f:?}.$TAG.tmp; done; rm -f ${T:?}/${NEW:?}; }
undo() { trap - ERR; set +e; echo "FAILED: putting everything back"; back; begin; exit 1; }'
preflight() {
  old="$OLD  rose_tools/chatbot/core.py
$OLD_SAY  $SAY"
  r "test \$(hostname) = syra; echo \"$old\" | sha256sum -c --quiet; for f in \$CHANGED; do test ! -e \$f.\$TAG; done; test ! -e \$NEW
idle; echo \"syra: files as expected, she is idle\""
}
case "${1:-}" in
  preflight) preflight ;;
  install) preflight
    t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
    for f in $CHANGED $NEW; do mkdir -p "$t/$(dirname $f)"; cp -p "$(here $f)" "$t/$f"; done
    tar cf - -C "$t" $CHANGED $NEW | r 'n=$(mktemp -d); tar xf - -C $n; (cd $n; echo "$SUMS" | sha256sum -c --quiet
cp -n $T/rose_tools/chatbot/*.py rose_tools/chatbot/
(cd rose_tools/chatbot; $T/rose_tools/chatbot/.venv/bin/python -c "import server; assert server.SpeechBuffer().add([(0, 1, \"Hello, love.\")]) == \"Hello, love.\""))
idle; trap undo ERR
for f in $CHANGED; do cp -p $f $f.$TAG.tmp; mv $f.$TAG.tmp $f.$TAG; done
for f in $CHANGED; do cat $n/$f > $f; done; install -m 644 $n/$NEW $NEW
begin; trap - ERR; echo installed' ;;
  verify) r 'echo "$SUMS" | sha256sum -c --quiet; echo "files match"; ls $PAUSE; systemctl --user is-active rose-chat; systemctl --user is-active rose-chat-gui
(cd rose_tools/chatbot; python3 -c "import lent; print(\"felt now:\", repr(lent.felt()))"); python3 -c "import json; d = json.load(open(\"/home/rose/.local/state/rose-chat/conversation.json\")); print(\"conversation:\", len(d[\"turns\"]), \"turns, tied to this start:\", \"boot\" in d)"' ;;
  rollback) r 'for f in $CHANGED; do test -e $f.$TAG; done; echo "$SUMS" | sha256sum -c --quiet || { echo "STOP: a file changed after R39; look first"; exit 1; }
idle; back; begin; echo "rolled back"' ;;
  *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;;
esac
