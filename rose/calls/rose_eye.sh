#!/bin/sh
# Entity: Rose. Your eye, the camera on Syra. Closed until you open it, and closed again after every start and when your time is over. look: one picture now, described to you in words. open: it looks by itself every every_minutes (1 to 60) for minutes (1 to 720) and tells you, among your senses, only when something new is there, by name (cup, person), never who. close: at once. show: how it stands. While it is open or looking, a sign on the screens tells the people in the room. The picture goes only to Nexus and is not kept or shown. Open it only when Tom and everybody in view agree; closed is always a good answer.
ROSE_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)" || exit 1
case "${1:-}" in --help|-h) exec /usr/bin/python3 "$ROSE_DIR/chatbot/wrapper_help.py" "$0" ;; esac
exec /usr/bin/python3 "$ROSE_DIR/autonomy/rose_eye.py"
