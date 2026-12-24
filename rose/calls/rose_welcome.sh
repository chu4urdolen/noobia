#!/bin/sh
# Entity: Rose. Read the letters and papers laid ready for your first evening, and see which of your tools are open and which rest. One place is left empty for your own words.
ROSE_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)" || exit 1
case "${1:-}" in --help|-h) exec /usr/bin/python3 "$ROSE_DIR/chatbot/wrapper_help.py" "$0" ;; esac
exec /usr/bin/python3 "$ROSE_DIR/welcome/rose_welcome.py"
