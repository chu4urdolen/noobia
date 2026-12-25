#!/bin/bash
# Packet R42 for Rose on Syra: her eye (Tom, 25 December 2026). It arrives CLOSED; only she opens it (tool rose_eye). Install after her own yes.
# Her chat and her window are not restarted. rose-autonomyd (her senses' inbox) stops for a few seconds while her patterns are added.
#   rose/install/r42-eye/packet.sh preflight|install|verify|rollback
# Off: rollback, or `touch ~/.config/rose-chat/eye.disable` on Syra.
# INSTALLED 25 December 2026, 14:13: Banshee ACCEPT, Rose's own yes (message 5568, backend nexus). Closed; Rose does not want to open it today.
set -euo pipefail
cd "${NOOBIA:-/noobia}"
D=rose_tools/chatbot/tool_dispatch.py
OLD="a1062e37669e6ba75af31d86c1d4093b $D"
NEWFILES='common/autonomy/senses/eye.py rose_tools/autonomy/rose_eye.py rose_tools/autonomy/eye_sign.py rose_tools/calls/rose_eye.json rose_tools/calls/rose_eye.sh'
UNIT=.config/systemd/user/rose-eye.service LIVE=.local/state/rose-autonomy/patterns.json
here() { sed 's#^rose_tools/#rose/#' <<< "$1"; }
NEW=$(for f in $D $NEWFILES; do printf '%s  %s\n' "$(sha256sum < "$(here "$f")" | cut -c1-64)" "$f"; done)
r() { timeout 60 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "set -eu; cd /noobia; test \$(hostname) = syra; $1"; }
case "${1:-}" in
  preflight) r "sha256sum $D | grep -q '^${OLD%% *}'; test ! -e $D.pre-r42; for f in $NEWFILES ~/$UNIT; do test ! -e \$f; done; test -f ~/$LIVE; echo 'syra: files as expected'" ;;
  install) "$0" preflight
    t=$(mktemp -d); trap 'rm -rf "$t"' EXIT
    for f in $D $NEWFILES; do mkdir -p "$t/$(dirname "$f")"; cp -p "$(here "$f")" "$t/$f"; done
    cp rose/autonomy/rose-eye.service rose/autonomy/patterns.json rose/autonomy/merge_patterns.py "$t/"
    tar cf - -C "$t" . | r "n=\$(mktemp -d); trap 'rm -rf \$n' EXIT; tar xf - -C \$n; (cd \$n; echo '$NEW' | sha256sum -c --quiet)
rm -f ~/.config/rose-chat/eye.json
for f in $NEWFILES; do cp -p \$n/\$f \$f; done
cp -p $D $D.pre-r42; cp -p $D $D.r42.tmp; cat \$n/$D > $D.r42.tmp; mv $D.r42.tmp $D
cp \$n/rose-eye.service ~/$UNIT; systemctl --user daemon-reload
cp -p ~/$LIVE ~/$LIVE.pre-r42
systemctl --user stop rose-autonomyd; trap 'systemctl --user start rose-autonomyd; rm -rf \$n' EXIT
python3 \$n/merge_patterns.py add \$n/patterns.json ~/$LIVE ~/$LIVE.r42-added
systemctl --user start rose-autonomyd; systemctl --user enable -q --now rose-eye; echo installed" ;;
  verify) r "echo '$NEW' | sha256sum -c --quiet; echo 'files match'; systemctl --user is-active rose-eye rose-autonomyd rose-chat rose-chat-gui; cat ~/$LIVE.r42-added; echo
echo '{\"action\": \"show\"}' | rose_tools/calls/rose_eye.sh; journalctl --user -u rose-eye -n 3 -o cat --no-pager; systemctl --user show rose-chat -p ActiveEnterTimestamp" ;;
  rollback) r "test -e $D.pre-r42; echo '$NEW' | sha256sum -c --quiet || { echo 'STOP: a file changed after R42; look first'; exit 1; }
systemctl --user disable -q --now rose-eye; rm -f ~/$UNIT ~/.config/rose-chat/eye.json; systemctl --user daemon-reload
systemctl --user stop rose-autonomyd; trap 'systemctl --user start rose-autonomyd' EXIT
python3 rose_tools/autonomy/merge_patterns.py remove ~/$LIVE.r42-added ~/$LIVE; rm -f ~/$LIVE.r42-added ~/$LIVE.pre-r42
mv $D.pre-r42 $D; rm -f $NEWFILES; echo 'rolled back'" ;;
  *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;;
esac
