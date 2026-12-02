#!/usr/bin/env bash
# nexus_web.sh — Nexus web service (:112): hub, Ollama view, and Aigel (intake, page, chat)
set -euo pipefail

export NOOBIA="${NOOBIA:-/noobia}"
cd "$NOOBIA/aigel/service"

PRIVATE_DIR="$NOOBIA/aigel/private"
mkdir -p "$PRIVATE_DIR"
chmod 0700 "$PRIVATE_DIR"

CHAT_TOKEN_FILE="$PRIVATE_DIR/chat_token"
if [[ ! -f "$CHAT_TOKEN_FILE" ]]; then
    python3 -c "import secrets; print(secrets.token_hex(24))" > "$CHAT_TOKEN_FILE"
    chmod 0600 "$CHAT_TOKEN_FILE"
fi

CHAT_TOKEN="$(cat "$CHAT_TOKEN_FILE")"
HOSTS_FILE="$PRIVATE_DIR/intake_hosts.json"
STATE_FILE="$PRIVATE_DIR/intake_state.json"

if [[ ! -f "$HOSTS_FILE" ]]; then
    echo "{}" > "$HOSTS_FILE"
    chmod 0600 "$HOSTS_FILE"
fi

# Switch: while this file exists Aigel neither receives nor thinks (pages still serve).
AIGEL_SWITCH=()
if [[ -e "$PRIVATE_DIR/aigel.disable" ]]; then
    AIGEL_SWITCH=(--no-aigel)
fi

exec /usr/bin/python3 "$NOOBIA/common/nexus_web/nexus_web.py" "${AIGEL_SWITCH[@]}" \
    --bind 0.0.0.0 \
    --port 112 \
    --hosts "$HOSTS_FILE" \
    --state "$STATE_FILE" \
    --chat-token "$CHAT_TOKEN"
