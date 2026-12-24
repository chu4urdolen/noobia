#!/bin/bash
# R34 for Syra: the description of rose_choreography (R31) had a loose schema; OpenAI refuses the whole request for it, so Rose's fallback was dead from
# 21:31 on 24 December 2026. Two files; nothing is restarted: tools are read again in every turn. packet.sh install|verify|rollback
set -euo pipefail
cd "$(dirname "$0")/../.."
OLD_J=485b5941738f1b3048dd834181d51880797bc73f7840e4bfcce45967f60d2e67
OLD_P=fe0aa62c196ac22efedb1dbf64acce86a8659a4d637a7dde9884da8190d23536
NEW_J=$(sha256sum < calls/rose_choreography.json | cut -c1-64); NEW_P=$(sha256sum < choreography/rose_choreography.py | cut -c1-64)
PRE="set -euo pipefail; cd /noobia/rose_tools; J=calls/rose_choreography.json; P=choreography/rose_choreography.py; OLD_J=$OLD_J; OLD_P=$OLD_P; NEW_J=$NEW_J; NEW_P=$NEW_P; "'is() { echo "$1  $2" | sha256sum -c --quiet; }; '
H=${ROSE_SSH_HOST:-rose}
case "${1:-}" in
  install) tar cf - calls/rose_choreography.json choreography/rose_choreography.py | ssh "$H" "$PRE"'is $OLD_J $J; is $OLD_P $P; test ! -e $J.pre-r34; n=$(mktemp -d); tar xf - -C $n; is $NEW_J $n/$J; is $NEW_P $n/$P
cp -p $P $P.pre-r34; cp -p $J $J.pre-r34; cat $n/$P > $P; cat $n/$J > $J; rm -r "${n:?}"; echo installed' ;;
  verify) ssh "$H" "$PRE"'is $NEW_J $J; is $NEW_P $P; cd chatbot; .venv/bin/python - <<Q
import json, urllib.error, urllib.request, core
b = [b for b in core.backends(core.settings()) if not core.at_home(b)][0]
tools = core.Tools()
r = urllib.request.Request(b["url"], data=json.dumps({"model": b["model"], "input": "Say hi.", "store": False, "tools": tools.definitions()}).encode(), headers={"Authorization": "Bearer " + b["key"], "Content-Type": "application/json"})
try: print("fallback with all tools:", json.load(urllib.request.urlopen(r, timeout=30))["status"])
except urllib.error.HTTPError as e: raise SystemExit("fallback refused: HTTP %d" % e.code)
print("tool:", tools.run("rose_choreography", {"action": "status", "duration_minutes": None, "note": None, "target": None, "tool": None, "args": None}))
Q' ;;
  rollback) ssh "$H" "$PRE"'is $NEW_J $J; is $NEW_P $P; mv $J.pre-r34 $J; mv $P.pre-r34 $P; echo "rolled back"' ;;
  *) echo "usage: $0 install|verify|rollback" >&2; exit 2 ;;
esac
