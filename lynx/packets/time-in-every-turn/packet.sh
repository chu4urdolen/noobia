#!/bin/bash
# Lynx: every turn begins with the date and time, "(It is Friday, 25 December 2026, 13:05.)" (her wish, message of 25 December 2026).
# One file, the common agent. It also carries 6dce9836 (Iris's repair), which changes nothing for Lynx: her speak_replies is off.
# No service is restarted: the worker starts agent.py anew for each turn. A turn that is running keeps the old file.
#   lynx/packets/time-in-every-turn/packet.sh preflight|install|verify|rollback      only after a second Noob's ACCEPT and Lynx's yes
# INSTALLED 25 December 2026, 13:36: Banshee ACCEPT, Lynx's own yes (message 5511, backend nexus); her next turn read the line correctly.
set -euo pipefail
cd "${NOOBIA:-/noobia}"
export OLD=b21cadb0dbb4682de2d4fdb36d3b8fdc2e104f63e830925338c9b9a3803acdbc      # 06daaa6a, installed 20 December
export SRC=common/autonomy/agent/agent.py
export NEW=829a280f81f191f1de3b3962f72b7f17c06d090bb12d8ea656f312e9fb5d712b
[ "${1:-}" != install ] || [ "$(sha256sum < $SRC | cut -c1-64)" = "$NEW" ] || { echo "STOP: $SRC changed since the review"; exit 1; }
r() { python3 - "$1" <<'P'
import os, subprocess, sys
sys.path.insert(0, 'common/forge_talk')
import forge_talk
head = ('set -eu; D=/usr/local/lib/noobia/autonomy/agent; F=$D/agent.py; B=$D/agent.py.pre-time; OLD=%s; NEW=%s\n'
        'h() { sha256sum "$1" | cut -c1-64; }\n' % (os.environ['OLD'], os.environ['NEW']))
source = open(os.environ['SRC'], 'rb').read() if sys.argv[1].startswith('# with file') else b''
done = subprocess.run(forge_talk.lynx_ssh("sh -c '" + (head + sys.argv[1]).replace("'", "'\\''") + "'"), input=source, timeout=60)
raise SystemExit(done.returncode)
P
}
case "${1:-}" in
  preflight) r 'test "$(h $F)" = $OLD || { echo "STOP: her agent.py is another version"; exit 1; }; test ! -e $B; ls -l $F; date; echo "lynx: as expected"' ;;
  install) "$0" preflight; r '# with file
trap "rm -f $D/.agent-new.py" EXIT
cat > $D/.agent-new.py; test "$(h $D/.agent-new.py)" = $NEW; chmod 644 $D/.agent-new.py; chown root:root $D/.agent-new.py
cd $D; PYTHONDONTWRITEBYTECODE=1 python3 -c "
import importlib.util as u, sys
sys.path.insert(0, \"$D\")
s = u.spec_from_file_location(\"agent_new\", \"$D/.agent-new.py\"); m = u.module_from_spec(s); sys.modules[\"agent_new\"] = m; s.loader.exec_module(m)
assert m._clock_checked() is True; print(m.now_line())"
cp -p $F $B; test "$(h $B)" = $OLD; mv $D/.agent-new.py $F; sync; echo installed' ;;
  verify) r 'test "$(h $F)" = $NEW; ls -l $F $B; tail -n 200 /var/log/lynx-agent.jsonl | grep -E "backend|error|cloud_fallback" | tail -n 4 | cut -c1-150; echo "files match"' ;;
  rollback) r 'test "$(h $F)" = $NEW && test "$(h $B)" = $OLD || { echo "STOP: a file changed since; look first"; exit 1; }; mv $B $F; sync; echo "rolled back"' ;;
  *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;;
esac
