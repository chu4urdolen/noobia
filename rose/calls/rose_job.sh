#!/bin/sh
# Entity: Rose. Start a background diagnostic and hear its result later, or check on your jobs. Jobs are read-only and finish within 90 seconds.
ROSE_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)" || exit 1
case "${1:-}" in --help|-h) exec /usr/bin/python3 "$ROSE_DIR/chatbot/wrapper_help.py" "$0" ;; esac
exec /usr/bin/python3 "$ROSE_DIR/jobs/rose_jobs.py"
