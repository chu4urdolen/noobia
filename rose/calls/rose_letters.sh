#!/bin/sh
# Entity: Rose. Write, keep, read, rewrite, or speak aloud your own private letters on Syra. Private by default: nothing here sends or shares a letter.
ROSE_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)" || exit 1
case "${1:-}" in --help|-h) exec /usr/bin/python3 "$ROSE_DIR/chatbot/wrapper_help.py" "$0" ;; esac
exec /usr/bin/python3 "$ROSE_DIR/letters/rose_letters.py"
