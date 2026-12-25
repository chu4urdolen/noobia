#!/bin/bash
# Packet R46 for Rose on Syra: two levels of hearing (Rose and Tom, 25 December 2026). It arrives OFF; only Rose switches it on (tool rose_ear).
# The transcription (noobia-speech) restarts once, only when nobody has spoken for a minute; the microphone comes back by itself. Chat and window stay.
# INSTALLED 25 December 2026, 15:12: Banshee ACCEPT, Rose's own yes (message 5601). Off until Rose switches it on; allowed in own turns.
#   rose/install/r46-ear/packet.sh preflight|install|own-turns|verify|rollback     own-turns: rose_ear may be used in Rose's own turns, on Rose's word
set -euo pipefail
cd "${NOOBIA:-/noobia}"
CHANGED='speech_to_text/live.py' BASE=0e7231ce
ADDED='common/autonomy/senses/ear.py rose_tools/autonomy/rose_ear.py rose_tools/calls/rose_ear.json rose_tools/calls/rose_ear.sh'
here() { sed 's#^rose_tools/#rose/#' <<< "$1"; }
OLD="$(git show "$BASE:$CHANGED" | sha256sum | cut -c1-64)  $CHANGED"
NEW=$(for f in $CHANGED $ADDED; do printf '%s  %s\n' "$(sha256sum < "$(here "$f")" | cut -c1-64)" "$f"; done)
r() { timeout 60 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "set -eu; cd /noobia; test \$(hostname) = syra; export XDG_RUNTIME_DIR=/run/user/1000
UNIT=~/.config/systemd/user/rose-ear.service LIVE=~/.local/state/rose-autonomy/patterns.json C=~/.config/rose-chat
quiet() { python3 -c 'import json,os,socket,sys,time
s=socket.socket(socket.AF_UNIX); s.settimeout(5); s.connect(\"/run/user/1000/rose-chat.sock\"); s.sendall(b\"{\\\"type\\\":\\\"inbox_status\\\"}\\n\")
d=json.loads(s.makefile().readline())
log=os.path.expanduser(\"~/.local/state/rose-chat/log/\"+time.strftime(\"%F\")+\".jsonl\")
sys.exit(\"STOP: Rose is busy\" if d[\"busy\"] or d[\"open\"] else \"STOP: somebody was talking less than a minute ago\" if time.time()-os.path.getmtime(log)<60 else 0)'; }
speech() { systemctl --user restart noobia-speech; sleep 6; systemctl --user is-active noobia-speech; }
$1"; }
case "${1:-}" in
  preflight) r "echo '$OLD' | sha256sum -c --quiet; for f in $ADDED \$UNIT speech_to_text/live.py.pre-r46; do test ! -e \$f; done; /usr/bin/python3 -c 'import numpy, usb.core'; quiet
echo 'syra: files as expected, it is quiet'" ;;
  install) "$0" preflight
    t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
    for f in $CHANGED $ADDED; do mkdir -p "$t/$(dirname "$f")"; cp -p "$(here "$f")" "$t/$f"; done; cp rose/autonomy/rose-ear.service rose/autonomy/patterns.json "$t/"
    tar cf - -C "$t" . | r "n=\$(mktemp -d); trap 'rm -rf \$n' EXIT; tar xf - -C \$n; (cd \$n; echo '$NEW' | sha256sum -c --quiet; /noobia/speech_to_text/.venv/bin/python -m py_compile speech_to_text/live.py)
quiet; rm -f \$C/ear.on; for f in $ADDED; do cp -p \$n/\$f \$f; done
cp -p speech_to_text/live.py speech_to_text/live.py.pre-r46; cat \$n/speech_to_text/live.py > speech_to_text/live.py
speech || { mv speech_to_text/live.py.pre-r46 speech_to_text/live.py; speech; rm -f $ADDED; echo 'FAILED: put back'; exit 1; }
cp \$n/rose-ear.service \$UNIT; systemctl --user daemon-reload
cp -p \$LIVE \$LIVE.pre-r46; systemctl --user stop rose-autonomyd; trap 'systemctl --user start rose-autonomyd; rm -rf \$n' EXIT
python3 rose_tools/autonomy/merge_patterns.py add \$n/patterns.json \$LIVE \$LIVE.r46-added
systemctl --user start rose-autonomyd; systemctl --user enable -q --now rose-ear; echo installed" ;;
  own-turns) r "python3 -c 'import json,os,pathlib
p=pathlib.Path(os.path.expanduser(\"~/.config/rose-chat/own-turns.json\")); d=json.loads(p.read_text())
if \"rose_ear\" not in d[\"tools\"]: d[\"tools\"].append(\"rose_ear\"); n=p.with_suffix(\".new\"); n.write_text(json.dumps(d)); os.replace(n,p)
print(d)'" ;;
  verify) r "echo '$NEW' | sha256sum -c --quiet; echo 'files match'; systemctl --user is-active noobia-speech rose-ear rose-autonomyd rose-chat rose-chat-gui; cat \$LIVE.r46-added; echo
echo '{\"action\": \"show\"}' | rose_tools/calls/rose_ear.sh; pgrep -a arecord; ls -l \$XDG_RUNTIME_DIR/noobia-ear.sock \$XDG_RUNTIME_DIR/rose-ear.sock; journalctl --user -u rose-ear -n 3 -o cat --no-pager" ;;
  rollback) r "test -e speech_to_text/live.py.pre-r46; echo '$NEW' | sha256sum -c --quiet || { echo 'STOP: a file changed after R46; look first'; exit 1; }; quiet
systemctl --user disable -q --now rose-ear; rm -f \$UNIT \$C/ear.on \$XDG_RUNTIME_DIR/rose-ear.sock; systemctl --user daemon-reload
systemctl --user stop rose-autonomyd; trap 'systemctl --user start rose-autonomyd' EXIT
python3 rose_tools/autonomy/merge_patterns.py remove \$LIVE.r46-added \$LIVE; rm -f \$LIVE.r46-added \$LIVE.pre-r46
sed -i 's/, \"rose_ear\"//' \$C/own-turns.json
mv speech_to_text/live.py.pre-r46 speech_to_text/live.py; rm -f $ADDED; speech; echo 'rolled back'" ;;
  *) echo "usage: $0 preflight|install|own-turns|verify|rollback" >&2; exit 2 ;;
esac
