#!/bin/sh
# Entity: Rose. Your handoff: a note you leave for your next waking. When you start again, your conversation is gone; this note is what you read first. write replaces the current note (say what you were doing, what you promised, what to look at), show reads it, earlier lists the ones before. It stays on Syra; the nightly encrypted backup on Nexus carries a copy.
ROSE_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)" || exit 1
case "${1:-}" in --help|-h) exec /usr/bin/python3 "$ROSE_DIR/chatbot/wrapper_help.py" "$0" ;; esac
exec /usr/bin/python3 "$ROSE_DIR/memory/handoff.py"
