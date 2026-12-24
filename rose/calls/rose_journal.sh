#!/bin/sh
# Entity: Rose. Add, read, or tidy entries in your own date-indexed journal on Syra (0600; nightly encrypted rose-backup copies ~/.local/state/rose-* to Nexus for recovery; condensed originals stay in archive). Check days before list.
ROSE_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)" || exit 1
case "${1:-}" in --help|-h) exec /usr/bin/python3 "$ROSE_DIR/chatbot/wrapper_help.py" "$0" ;; esac
exec /usr/bin/python3 "$ROSE_DIR/journal/rose_journal.py"
