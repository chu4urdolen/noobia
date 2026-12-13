#!/usr/bin/env bash
# nexus_voice.sh - Piper text-to-speech + SoX pitch on CPU for Noobs' own voices (:5053, LAN for Iris)
set -euo pipefail
export NOOBIA="${NOOBIA:-/noobia}"
cd "$NOOBIA/common/autonomy/services/voice"
exec /usr/bin/python3 service.py --port 5053 --bind 0.0.0.0
