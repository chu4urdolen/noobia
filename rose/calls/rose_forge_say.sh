#!/bin/sh
# Entity: Rose. Speak with other Noobs via Forge talk (one Noob privately with say, the whole Forge with broadcast, or an open Council with council; who checks who is online without sending anything).
ROSE_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)" || exit 1
case "${1:-}" in --help|-h) exec /usr/bin/python3 "$ROSE_DIR/chatbot/wrapper_help.py" "$0" ;; esac
exec /usr/bin/python3 "$ROSE_DIR/forge_talk/rose_forge_say.py"
