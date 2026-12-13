#!/usr/bin/env bash
# nexus_auris.sh - Auris unified voice & acoustic analysis service on CPU (:5054)
set -euo pipefail
export NOOBIA="${NOOBIA:-/noobia}"
export HF_HOME="$NOOBIA/common/runtime/models/hf"
export HF_HUB_OFFLINE=1          # weights are pre-fetched by install.sh auris
export PYTHONPATH="$NOOBIA${PYTHONPATH:+:$PYTHONPATH}"
cd "$NOOBIA"
exec "$NOOBIA/common/runtime/auris-venv/bin/python" -m common.auris.service --port 5054 --bind 0.0.0.0
