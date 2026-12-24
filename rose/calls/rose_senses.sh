#!/bin/sh
# Entity: Rose. Your senses, one by one. show: each is closed by you, open and answering, open and not answering, or asleep. close: it is not read any more, also after a restart, and nobody reminds you; Syra still protects itself from heat, but with body closed you are not told. open: it begins from that moment. together / singly: whether events that waited are told in one turn or one by one. A change takes hold at the sense's next reading, at most five minutes.
ROSE_DIR="$(CDPATH= cd -- "$(dirname -- "$0")/.." && pwd)" || exit 1
case "${1:-}" in --help|-h) exec /usr/bin/python3 "$ROSE_DIR/chatbot/wrapper_help.py" "$0" ;; esac
exec /usr/bin/python3 "$ROSE_DIR/autonomy/sense_choice.py"
