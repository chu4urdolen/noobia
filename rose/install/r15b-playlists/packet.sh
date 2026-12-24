#!/bin/bash
# Install packet R15b for Rose on Syra: Aria's review of R15 (2026-12-24). Songs are checked again when opened and served only in their own
# turn; the playing place survives every change of the list. Install after R15. Restarts only rose-display-media, and only while nothing plays.
#   rose/install/r15b-playlists/packet.sh preflight|install|verify|rollback
set -eu
cd "${NOOBIA:-/noobia}"
OLD=ce075ad3                      # the versions this packet replaces (R15)
TAG=pre-r15b
CHANGED="chatbot/media_server.py chatbot/playlists.py"
D=/noobia/rose_tools
r() { timeout 60 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "export XDG_RUNTIME_DIR=/run/user/1000; cd $D; $*"; }
new() { (cd rose && sha256sum $CHANGED); }
old() { for f in $CHANGED; do printf '%s  %s\n' "$(git show "$OLD:rose/$f" | sha256sum | cut -c1-64)" "$f"; done; }
preflight() { r "set -eu; test \$(hostname) = syra; echo '$(old)' | sha256sum -c --quiet; for f in $CHANGED; do test ! -e \$f.$TAG; done
  python3 -c 'import sys;sys.path.insert(0,\"chatbot\");from media_client import request;s=request({\"action\":\"status\"});print(\"player:\",s[\"mode\"]);sys.exit(s[\"mode\"]!=\"idle\")'
  echo 'syra: files as expected, nothing is playing'"; }
restart() { r "systemctl --user restart rose-display-media && sleep 2 && systemctl --user is-active rose-display-media"; }
install_() {
  preflight
  tar cf - -C rose $CHANGED | r "set -eu; n=\$(mktemp -d); tar xf - -C \$n; echo '$(new)' > \$n/S; (cd \$n; sha256sum -c --quiet S; python3 -m py_compile chatbot/*.py)
    for f in $CHANGED; do cp -p \$f \$f.$TAG; cat \$n/\$f > \$f; done; rm -r \$n"
  restart
}
verify() { r "set -e; echo '$(new)' | sha256sum -c --quiet; echo 'files match'; systemctl --user is-active rose-display-media
  echo '{\"action\":\"show\",\"list\":null,\"items\":[],\"number\":null,\"to\":null}' | calls/rose_playlist.sh"; }
rollback() { r "set -eu; for f in $CHANGED; do mv \$f.$TAG \$f; done"; restart; echo 'rolled back to R15'; }
case "${1:-}" in preflight|verify|rollback) "$1" ;; install) install_ ;; *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;; esac
