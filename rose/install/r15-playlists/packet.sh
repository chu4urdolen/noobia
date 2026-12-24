#!/bin/bash
# Install packet R15 for Rose on Syra: playlists of YouTube links and songs from ~/Music (Tom, 2026-12-24). Her player also plays local songs
# now, without the internet. Restarts only rose-display-media, and only while nothing plays. No sudo.
#   rose/install/r15-playlists/packet.sh preflight|install|verify|rollback
set -eu
cd "${NOOBIA:-/noobia}"
OLD=50a1ab7e                      # the versions this packet replaces
TAG=pre-r15
CHANGED="chatbot/media_server.py chatbot/media_client.py chatbot/player.html chatbot/tool_dispatch.py chatbot/youtube_api.py chatbot/create_wrappers.py calls/rose_youtube_play.json calls/rose_display_status.json"
NEW="chatbot/playlists.py calls/rose_playlist.sh calls/rose_playlist.json"
D=/noobia/rose_tools
r() { timeout 60 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "export XDG_RUNTIME_DIR=/run/user/1000; cd $D; $*"; }
new() { (cd rose && sha256sum $CHANGED $NEW); }
old() { for f in $CHANGED; do printf '%s  %s\n' "$(git show "$OLD:rose/$f" | sha256sum | cut -c1-64)" "$f"; done; }
preflight() { r "set -eu; test \$(hostname) = syra; echo '$(old)' | sha256sum -c --quiet; for f in $NEW; do test ! -e \$f; done; for f in $CHANGED; do test ! -e \$f.$TAG; done
  printf '%s\n' '{\"action\":\"status\"}' | python3 -c 'import sys;sys.path.insert(0,\"chatbot\");from media_client import request;s=request({\"action\":\"status\"});print(\"player:\",s[\"mode\"]);sys.exit(s[\"mode\"]!=\"idle\")'
  echo 'syra: files as expected, nothing is playing'"; }
restart() { r "systemctl --user restart rose-display-media && sleep 2 && systemctl --user is-active rose-display-media"; }
install_() {
  preflight
  tar cf - -C rose $CHANGED $NEW | r "set -eu; n=\$(mktemp -d); tar xf - -C \$n; echo '$(new)' > \$n/S; (cd \$n; sha256sum -c --quiet S; python3 -m py_compile chatbot/*.py)
    for f in $CHANGED; do cp -p \$f \$f.$TAG; cat \$n/\$f > \$f; done; cp \$n/chatbot/playlists.py chatbot/; cp -p \$n/calls/rose_playlist.sh \$n/calls/rose_playlist.json calls/; rm -r \$n"
  restart
}
verify() { r "set -e; echo '$(new)' | sha256sum -c --quiet; echo 'files match'; systemctl --user is-active rose-display-media
  echo '{\"action\":\"show\",\"list\":null,\"items\":[],\"number\":null,\"to\":null}' | calls/rose_playlist.sh"; }
rollback() { r "set -eu; for f in $CHANGED; do mv \$f.$TAG \$f; done; rm $NEW"; restart; echo 'rolled back; her lists stay in ~/.config/rose-chat/playlists.json'; }
case "${1:-}" in preflight|verify|rollback) "$1" ;; install) install_ ;; *) echo "usage: $0 preflight|install|verify|rollback" >&2; exit 2 ;; esac
