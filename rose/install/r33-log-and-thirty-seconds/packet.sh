#!/bin/bash
# Install packet R33 for Rose on Syra (Tom, 24 December 2026; Rose: "The daily log on Syra is welcome", and yes to the 30 seconds). Everything heard,
# noise included, what reaches her, her answers and her tools are kept in ~/.local/state/rose-chat/log/YYYY-MM-DD.jsonl (0600); "love" sends only
# the last 30 seconds. What the older chat still has (recent conversation, inbox of seven days) is copied into the log folder first. No sudo.
# Restarts rose-chat; the open conversation stays. A rollback leaves the log where it is.
#   rose/install/r33-log-and-thirty-seconds/packet.sh preflight|install|verify|rollback
set -euo pipefail
cd "${NOOBIA:-/noobia}"
OLD=a18f51fa      # the commit whose files are on Syra now
CHANGED="rose_tools/chatbot/server.py rose_tools/chatbot/agent.md rose_tools/chatbot/dashboard.py"
NEW="rose_tools/chatbot/talk_log.py"
here() { sed "s#rose_tools/#rose/#g" <<< "$1"; }
sums() { for f in $CHANGED $NEW; do printf "%s  %s\n" "$(sha256sum < "$(here $f)" | cut -c1-64)" "$f"; done; }
r() { timeout 90 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "CHANGED='$CHANGED' NEW='$NEW' SUMS='$(sums)' bash -c '$REMOTE
$1'"; }
REMOTE='set -Eeuo pipefail; export XDG_RUNTIME_DIR=/run/user/1000; TAG=pre-r33; T=/noobia; cd $T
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
  old=$(for f in $CHANGED; do printf '%s  %s\n' "$(git show "$OLD:$(here $f)" | sha256sum | cut -c1-64)" "$f"; done)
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
python3 - <<P
import json, os, pathlib, sqlite3
home = pathlib.Path("/home/rose/.local/state/rose-chat"); log = home / "log"; os.umask(0o077); log.mkdir(mode=0o700, exist_ok=True)
db = sqlite3.connect("file:%s?mode=ro" % (home / "inbox.db"), uri=True); db.row_factory = sqlite3.Row
kept = {"conversation": json.loads((home / "conversation.json").read_text()), "inbox": [dict(r) for r in db.execute("select * from items order by row")]}
if not (log / "before-the-log.json").exists():
    with open(log / "before-the-log.json", "x") as file: json.dump(kept, file, ensure_ascii=False, default=str)
print("kept from before:", len(kept["conversation"]["turns"]), "turns,", len(kept["inbox"]), "messages")
P
for f in $CHANGED; do cat $n/$f > $f; done; install -m 644 $n/$NEW $NEW
begin; trap - ERR; echo installed' ;;
  verify) r 'echo "$SUMS" | sha256sum -c --quiet; echo "files match"; ls $PAUSE; systemctl --user is-active rose-chat; systemctl --user is-active rose-chat-gui
ls -l /home/rose/.local/state/rose-chat/log/' ;;
  rollback) r 'for f in $CHANGED; do test -e $f.$TAG; done; echo "$SUMS" | sha256sum -c --quiet || { echo "STOP: a file changed after R33; look first"; exit 1; }
idle; back; begin; echo "rolled back"' ;;
  *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;;
esac
