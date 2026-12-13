#!/usr/bin/env bash
# nexus_oculus.sh - Oculus unified visual perception service on CPU (:5056)
set -euo pipefail
export NOOBIA="${NOOBIA:-/noobia}"
export PYTHONPATH="$NOOBIA${PYTHONPATH:+:$PYTHONPATH}"
cd "$NOOBIA"
exec "$NOOBIA/common/runtime/vision-venv/bin/python" -m common.oculus.service --port 5056 --bind 0.0.0.0
