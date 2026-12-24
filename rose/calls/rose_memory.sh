#!/bin/sh
# Entity: Rose. Your life story: review, change, settle or discard the drafts of your Yesterday, write it yourself, or show your Life so far and Yesterday.
ROSE_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)" || exit 1
case "${1:-}" in --help|-h) exec /usr/bin/python3 "$ROSE_DIR/chatbot/wrapper_help.py" "$0" ;; esac
exec /usr/bin/python3 "$ROSE_DIR/memory/lifestory.py"
