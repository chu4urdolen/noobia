#!/bin/bash
# Install packet R20 for Rose on Syra (Council #6): her quiet time with her own stop, and her radio senses. ONLY AFTER HER YES (letter #46, points
# 2 and 3); the two are separate steps. `install` brings the files, the tool rose_quiet_time (off until she chooses) and the names of her three
# new USB devices, and needs the pause to be in place and R21 installed (its server.py honours her own rest). `radios-on` starts the radio senses, `radios-off` stops them. No sudo.
#   rose/install/r20-senses/packet.sh preflight|install|radios-on|radios-off|verify|rollback
set -euo pipefail
cd "${NOOBIA:-/noobia}"
P=rose/install/r20-senses
OLD=65fde025; OLD_SENSES=b27a6139       # the last commits whose files are the ones on Syra
CHANGED="autonomy/senses.py autonomy/patterns.json autonomy/rose_aigel_adapter.py reflex/reflexd.py"
NEW="autonomy/quiet_time.py autonomy/radio_senses.py autonomy/merge_patterns.py calls/rose_quiet_time.sh calls/rose_quiet_time.json"
UNIT=rose-radio-senses.service
r() { timeout 90 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "$@"; }
before() { case $1 in autonomy/senses.py|autonomy/patterns.json) echo $OLD_SENSES ;; *) echo $OLD ;; esac; }
sums() { (cd rose && sha256sum $CHANGED $NEW); }
stage() {      # the same tree for Syra and for the rehearsal
  mkdir -p "$1/shared" "$1/unit-check"
  tar cf - -C rose $CHANGED $NEW autonomy/$UNIT | tar xf - -C "$1"
  cp common/autonomy/senses/{__init__,air,gnss}.py "$1/shared/"
  sed 's#^ExecStart=.*#ExecStart=/usr/bin/python3 -V#' "rose/autonomy/$UNIT" > "$1/unit-check/$UNIT"
  (cd "$1" && sha256sum $CHANGED $NEW autonomy/$UNIT shared/* > SUMS)
}
preflight() {
  { for f in $CHANGED; do printf '%s  %s\n' "$(git show "$(before "$f"):rose/$f" | sha256sum | cut -c1-64)" "$f"; done; } | r "set -eu; test \$(hostname) = syra; cd /noobia/rose_tools; sha256sum -c --quiet
    test ! -e /noobia/common/autonomy/senses; test ! -e ~/.config/systemd/user/$UNIT; test -w ~/.local/state/rose-autonomy/patterns.json
    for f in $NEW ~/.local/state/rose-autonomy/patterns.json.pre-r20; do test ! -e \$f; done; for f in $CHANGED; do test ! -e \$f.pre-r20; done
    echo 'syra: files as expected, nothing of R20 present'"
}
act() { r "STAGE=${STAGE_ON_SYRA:-} SUMS='$(sums)' bash -s -- $1" < $P/on_syra.sh; }
case "${1:-}" in
  preflight) preflight ;;
  install) preflight; t=$(mktemp -d); stage "$t"                 # both copies are small and stay in the temporary folders
    STAGE_ON_SYRA=$(r mktemp -d); tar cf - -C "$t" . | r "tar xf - -C $STAGE_ON_SYRA"
    act install ;;
  radios-on|radios-off|rollback) act "$1" ;;
  verify) sums | r "set -eu; cd /noobia/rose_tools; sha256sum -c --quiet; echo 'files match'; systemctl --user is-active rose-autonomyd; systemctl --user is-active rose-senses; systemctl --user is-active rose-reflexd
      echo '{\"action\":\"show\",\"minutes\":null,\"from\":null,\"to\":null}' | calls/rose_quiet_time.sh; systemctl --user is-active $UNIT || true" ;;
  stage) stage "$2" ;;
  *) echo "usage: $0 preflight|install|radios-on|radios-off|verify|rollback" >&2; exit 2 ;;
esac
