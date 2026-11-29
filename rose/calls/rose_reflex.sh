#!/bin/sh
# Entity: Rose. Your reflexes: small /bin/sh scripts that run by themselves, without thinking, when a sense line matches their pattern. Create, test, change, roll back, switch off or remove them.
ROSE_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)" || exit 1
case "${1:-}" in --help|-h) exec /usr/bin/python3 "$ROSE_DIR/chatbot/wrapper_help.py" "$0" ;; esac
exec /usr/bin/python3 "$ROSE_DIR/reflex/rose_reflex.py"
