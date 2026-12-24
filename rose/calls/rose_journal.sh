#!/bin/sh
# Entity: Rose. Add, read, or tidy entries in your own private date-indexed journal on Syra. Private by default: nothing is shared unless you choose to share it.
ROSE_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)" || exit 1
case "${1:-}" in --help|-h) exec /usr/bin/python3 "$ROSE_DIR/chatbot/wrapper_help.py" "$0" ;; esac
exec /usr/bin/python3 "$ROSE_DIR/journal/rose_journal.py"
