#!/bin/sh
# Entity: Rose. Ask Codex to write or change code in your own workspace ~/rose-code, and hear the result later. It works in a closed room: it sees only that folder, no network, no keys, no devices. Thinks on Nexus only. Every task is a Git commit.
ROSE_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)" || exit 1
case "${1:-}" in --help|-h) exec /usr/bin/python3 "$ROSE_DIR/chatbot/wrapper_help.py" "$0" ;; esac
exec /usr/bin/python3 "$ROSE_DIR/code/rose_code.py"
