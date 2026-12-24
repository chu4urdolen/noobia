#!/bin/bash
# R30 for Syra (Tom, 24 December 2026): the built-in Bluetooth adapter belongs to the JBL, permanently; the USB adapter is for everything else.
# Adds the user service rose-jbl-link beside the existing keep-alive. Interrupts nothing that is playing. packet.sh install|verify|rollback
set -euo pipefail
cd "$(dirname "$0")/../../voice"
PRE='set -euo pipefail; export XDG_RUNTIME_DIR=/run/user/1000; V=/noobia/rose_tools/voice; U=~/.config/systemd/user; '
H=${ROSE_SSH_HOST:-rose}
case "${1:-}" in
  install) tar cf - jbl_link.py rose-jbl-link.service | ssh "$H" "$PRE"'test ! -e $V/jbl_link.py; test ! -e $U/rose-jbl-link.service; n=$(mktemp -d); tar xf - -C $n
python3 -c "import sys; sys.path.insert(0, \"$n\"); import jbl_link as j; home, others = j.adapters(); assert home; print(\"for the JBL:\", home, \"| for the rest:\", others, \"| sink:\", j.sink())"
install -m 755 $n/jbl_link.py $V/; install -m 644 $n/rose-jbl-link.service $U/; rm -r "${n:?}"; systemctl --user daemon-reload; systemctl --user enable --now rose-jbl-link; echo installed' ;;
  verify) ssh "$H" "$PRE"'sleep 4; systemctl --user is-active rose-jbl-link rose-jbl-keepalive; systemctl --user is-enabled rose-jbl-link rose-jbl-keepalive
for h in $(ls /sys/class/bluetooth | grep -v :); do for k in Powered Pairable; do echo "$h $k $(busctl --system get-property org.bluez /org/bluez/$h org.bluez.Adapter1 $k)"; done; done; wpctl status | grep "JBL.*vol"' ;;
  rollback) ssh "$H" "$PRE"'systemctl --user disable --now rose-jbl-link; rm -f $U/rose-jbl-link.service $V/jbl_link.py; systemctl --user daemon-reload
busctl --system set-property org.bluez /org/bluez/$(for h in $(ls /sys/class/bluetooth | grep -v :); do readlink -f /sys/class/bluetooth/$h/device | grep -q /usb || echo $h; done | head -1) org.bluez.Adapter1 Pairable b true; echo "rolled back"' ;;
  *) echo "usage: $0 install|verify|rollback" >&2; exit 2 ;;
esac
