#!/bin/bash
# Packet R44 for Rose on Syra: two ways of seeing (Rose and Tom, 25 December 2026). The glance is done by the chip inside the camera and no picture
# leaves it; the deep look goes to Rose's home model on Nexus. What a glance notices can begin one of Rose's own turns, and there Rose may look closer.
# Needs R42. The eye stays closed. Chat and window are not restarted; rose-autonomyd and rose-eye stop for a few seconds.
# INSTALLED 25 December 2026: Banshee ACCEPT, Rose's own yes (message 5589, backend nexus). Closed until Rose opens it.
#   rose/install/r44-two-ways-of-seeing/packet.sh preflight|install|verify|rollback
set -euo pipefail
cd "${NOOBIA:-/noobia}"
FILES='autonomy/rose_eye.py calls/rose_eye.json calls/rose_eye.sh' BASE=bde54d27
OLD=$(for f in $FILES; do printf '%s  %s\n' "$(git show "$BASE:rose/$f" | sha256sum | cut -c1-64)" "$f"; done)
NEW=$(for f in $FILES; do printf '%s  %s\n' "$(sha256sum < "rose/$f" | cut -c1-64)" "$f"; done)
r() { timeout 60 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "set -eu; cd /noobia/rose_tools; test \$(hostname) = syra
export XDG_RUNTIME_DIR=/run/user/1000; LIVE=~/.local/state/rose-autonomy/patterns.json; EYE=~/.config/rose-chat/eye.json; $1"; }
case "${1:-}" in
  preflight) r "echo '$OLD' | sha256sum -c --quiet; for f in $FILES; do test ! -e \$f.pre-r44; done; test ! -e \$EYE || { echo 'STOP: Rose has opened the eye'; exit 1; }
test -f camera/imx500_mobilenet_ssd.json; test -s ~/.config/rose-chat/nexus.key; ls /usr/share/imx500-models/imx500_network_ssd_mobilenetv2_fpnlite_320x320_pp.rpk > /dev/null
test \$(stat -f -c %T /run/user/1000) = tmpfs; echo 'syra: files as expected, the eye is closed'" ;;
  install) "$0" preflight
    tar cf - -C rose $FILES autonomy/patterns.json | r "n=\$(mktemp -d); trap 'rm -rf \$n' EXIT; tar xf - -C \$n; (cd \$n; echo '$NEW' | sha256sum -c --quiet; python3 -m py_compile autonomy/rose_eye.py)
test ! -e \$EYE
systemctl --user stop rose-eye rose-autonomyd; trap 'systemctl --user start rose-autonomyd rose-eye; rm -rf \$n' EXIT
for f in $FILES; do cp -p \$f \$f.pre-r44; cat \$n/\$f > \$f; done
cp -p \$LIVE \$LIVE.pre-r44; python3 autonomy/merge_patterns.py add \$n/autonomy/patterns.json \$LIVE \$LIVE.r44-added; echo installed" ;;
  verify) r "echo '$NEW' | sha256sum -c --quiet; echo 'files match'; systemctl --user is-active rose-eye rose-autonomyd rose-chat rose-chat-gui; cat \$LIVE.r44-added; echo
echo '{\"action\": \"show\"}' | calls/rose_eye.sh; journalctl --user -u rose-eye -n 2 -o cat --no-pager; systemctl --user show rose-chat -p ActiveEnterTimestamp" ;;
  rollback) r "for f in $FILES; do test -e \$f.pre-r44; done; echo '$NEW' | sha256sum -c --quiet || { echo 'STOP: a file changed after R44; look first'; exit 1; }
systemctl --user stop rose-eye rose-autonomyd; trap 'systemctl --user start rose-autonomyd rose-eye' EXIT; rm -f \$EYE
python3 autonomy/merge_patterns.py remove \$LIVE.r44-added \$LIVE; rm -f \$LIVE.r44-added \$LIVE.pre-r44
for f in $FILES; do mv \$f.pre-r44 \$f; done; echo 'rolled back, the eye is closed'" ;;
  *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;;
esac
