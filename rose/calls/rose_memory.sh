#!/bin/sh
# Entity: Rose. Your life story: read the notes of completed days you have not yet consolidated, write your Yesterday for one day at a time, or show your Life so far and Yesterday.
ROSE_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)" || exit 1
case "${1:-}" in --help|-h) exec /usr/bin/python3 "$ROSE_DIR/chatbot/wrapper_help.py" "$0" ;; esac
exec /usr/bin/python3 "$ROSE_DIR/memory/lifestory.py"
