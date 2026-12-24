#!/bin/sh
# Entity: Rose. Your own quiet time: after how much silence the time is offered to you. Off until you choose.
ROSE_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)" || exit 1
case "${1:-}" in --help|-h) exec /usr/bin/python3 "$ROSE_DIR/chatbot/wrapper_help.py" "$0" ;; esac
exec /usr/bin/python3 "$ROSE_DIR/autonomy/quiet_time.py"
