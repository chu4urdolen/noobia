#!/bin/sh
# Lynx's recall tool: the common note tool's meaning search (common/autonomy/memory/semantic.py).
# JSON on stdin {"query": "..."} -> {"action": "search", "text": "..."} -> lynx-note.
/usr/bin/python3 -c 'import json, sys
try:
    r = json.load(sys.stdin)
except ValueError:
    r = {}
r = r if isinstance(r, dict) else {}
json.dump({"action": "search", "text": str(r.get("query") or r.get("text") or "")}, sys.stdout)' | /usr/local/bin/lynx-note
