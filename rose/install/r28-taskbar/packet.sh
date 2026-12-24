#!/bin/bash
# R28 for Syra (Tom, 24 December 2026): a taskbar on all three screens, above every window, with a button that opens Rose's window again; her window
# leaves room for it. Touches neither her chat nor her pause. packet.sh install|verify|rollback
set -euo pipefail
cd "$(dirname "$0")"
H=${ROSE_SSH_HOST:-rose}
PRE='set -euo pipefail; export XDG_RUNTIME_DIR=/run/user/1000; P=~/.config/wf-panel-pi; U=~/.config/systemd/user; A=~/.config/autostart; B=/noobia/rose_tools/chatbot; K=~/.local/state/noobia/r28; '
case "${1:-}" in
  install)
    tar cf - wf-panel-pi.ini screen1.ini screen2.ini rose-taskbar@.service rose-taskbar.desktop -C ../../chatbot dashboard.py | ssh "$H" "$PRE"'
test ! -e $K || { echo "already installed"; exit 1; }; n=$(mktemp -d); tar xf - -C $n; python3 -m py_compile $n/dashboard.py; mkdir -p $K $P $U $A
if [ -e $P/wf-panel-pi.ini.pre-taskbar ]; then mv $P/wf-panel-pi.ini.pre-taskbar $K/wf-panel-pi.ini; else cp -p $P/wf-panel-pi.ini $K/; fi
cp -p $B/dashboard.py $K/
cat $n/wf-panel-pi.ini > $P/wf-panel-pi.ini; cat $n/dashboard.py > $B/dashboard.py
install -m 644 $n/screen1.ini $n/screen2.ini $P/; install -m 644 $n/rose-taskbar@.service $U/; install -m 644 $n/rose-taskbar.desktop $A/; rm -r "${n:?}"
pkill -x wf-panel-pi || true; systemctl --user daemon-reload; systemctl --user start rose-taskbar@1 rose-taskbar@2; systemctl --user restart rose-chat-gui; sleep 5; echo installed' ;;
  verify) ssh "$H" "$PRE"'systemctl --user is-active rose-taskbar@1 rose-taskbar@2 rose-chat-gui rose-chat; ls $A/rose-taskbar.desktop; echo "taskbars: $(pgrep -xc wf-panel-pi)"' ;;
  rollback) ssh "$H" "$PRE"'test -d $K; systemctl --user stop rose-taskbar@1 rose-taskbar@2; rm -f $A/rose-taskbar.desktop $U/rose-taskbar@.service $P/screen1.ini $P/screen2.ini
cat $K/wf-panel-pi.ini > $P/wf-panel-pi.ini; cat $K/dashboard.py > $B/dashboard.py; rm -r "${K:?}"
systemctl --user daemon-reload; pkill -x wf-panel-pi || true; systemctl --user restart rose-chat-gui; echo "rolled back"' ;;
  *) echo "usage: $0 install|verify|rollback" >&2; exit 2 ;;
esac
