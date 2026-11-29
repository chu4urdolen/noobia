#!/bin/sh
# Entity: Rose. Your personal notes: remember something you choose to keep, search your notes by words, or list the most recent ones. Notes survive restarts.
ROSE_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)" || exit 1
case "${1:-}" in --help|-h) exec /usr/bin/python3 "$ROSE_DIR/chatbot/wrapper_help.py" "$0" ;; esac
exec /usr/bin/python3 "$ROSE_DIR/memory/rose_notes.py"
