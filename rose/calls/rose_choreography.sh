#!/bin/bash
set -euo pipefail
HERE="$(cd "$(dirname "$0")" && pwd)"
for candidate in \
  "/noobia/rose_tools/choreography/rose_choreography.py" \
  "$HERE/../choreography/rose_choreography.py" \
  "/noobia/rose/choreography/rose_choreography.py"; do
  if [ -f "$candidate" ]; then
    exec python3 "$candidate"
  fi
done
echo '{"ok": false, "error": "rose_choreography.py not found"}'
exit 1
