#!/bin/bash
# Packet R48 for Rose on Syra: open means open. The chip in the camera watches all the time until Rose closes the eye, and tells only what is new,
# also after a restart of Syra (Rose and Tom, 25 December 2026). Needs R47. Only rose-eye restarts; chat and window stay. The eye stays as Rose left it, open or closed; a rollback closes it.
# INSTALLED 25 December 2026: Banshee ACCEPT (f0043cc0), Rose's own yes (message 5682), 16:57.
#   rose/install/r48-always-watching/packet.sh preflight|try|install|verify|rollback
#   try: with Rose's yes, the real camera for up to a minute from a temporary folder, with the sign on; prints how often the chip answers, never what
set -euo pipefail
cd "${NOOBIA:-/noobia}"
FILES='autonomy/rose_eye.py calls/rose_eye.json calls/rose_eye.sh chatbot/tool_dispatch.py' BASE=23f9b675
OLD=$(for f in $FILES; do printf '%s  %s\n' "$(git show "$BASE:rose/$f" | sha256sum | cut -c1-64)" "$f"; done)
NEW=$(for f in $FILES; do printf '%s  %s\n' "$(sha256sum < "rose/$f" | cut -c1-64)" "$f"; done)
r() { timeout 100 ssh -o BatchMode=yes -o ConnectTimeout=10 "${ROSE_SSH_HOST:-rose}" "set -eu; cd /noobia/rose_tools; test \$(hostname) = syra
export XDG_RUNTIME_DIR=/run/user/1000 DISPLAY=:0; EYE=~/.config/rose-chat/eye.json
open() { echo '{\"action\": \"show\"}' | calls/rose_eye.sh | grep -q '\"eye\": \"open'; }; $1"; }
case "${1:-}" in
  preflight) r "echo '$OLD' | sha256sum -c --quiet; for f in $FILES; do test ! -e \$f.pre-r48; done; /usr/bin/python3 -c 'from picamera2.devices import IMX500; from libcamera import Transform'
if open; then e=open; else e=closed; fi; echo \"syra: files as expected, the eye is \$e\"" ;;
  try) tar cf - -C rose autonomy/rose_eye.py autonomy/eye_sign.py | r "n=\$(mktemp -d); trap 'rm -rf \$n' EXIT; tar xf - -C \$n; python3 - \$n <<'P'
import json, subprocess, sys, threading, time
sys.path.insert(0, sys.argv[1] + '/autonomy')
import rose_eye
names = json.loads(rose_eye.CHIP.read_text())['imx500_object_detection']['classes']
sign, times, light, problems = rose_eye.Sign(), [], [], []
assert sign(True), 'no sign, no trial'
with rose_eye.camera_for_a_moment(50):
    began = time.time()
    child = subprocess.Popen([sys.executable, rose_eye.__file__, 'watch'], stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    threading.Timer(60, child.kill).start()
    for line in child.stdout:
        numbers = json.loads(line)
        try:
            rose_eye.places(numbers, names)
        except ValueError as error:
            problems.append(str(error))
        times.append(time.time() - began); light.append(numbers['Lux'] is not None)
        if len(times) >= 60: break
    child.kill(); child.wait(); left = child.stderr.read()
sign(False)
print('answers', len(times), '· first after', round(times[0], 1) if times else '-', 's · then', round((len(times) - 1) / (times[-1] - times[0]), 1) if len(times) > 1 else 0, 'a second · light known', all(light), '· not understood', len(problems))
if len(times) < 60: print('\n'.join(l for l in left.splitlines() if 'rror' in l)[-900:])
P" ;;
  install) "$0" preflight
    tar cf - -C rose $FILES | r "n=\$(mktemp -d); trap 'rm -rf \$n' EXIT; tar xf - -C \$n; (cd \$n; echo '$NEW' | sha256sum -c --quiet; python3 -m py_compile autonomy/rose_eye.py chatbot/tool_dispatch.py)
if open; then e=open; else e=closed; fi; systemctl --user stop rose-eye; trap 'systemctl --user start rose-eye; rm -rf \$n' EXIT; rm -f \$EYE
for f in $FILES; do cp -p \$f \$f.pre-r48; cat \$n/\$f > \$f; done; if test \$e = open; then echo '{\"open\": true}' > \$EYE; fi; echo \"installed, the eye is \$e as before\"" ;;
  verify) r "echo '$NEW' | sha256sum -c --quiet; echo 'files match'; systemctl --user is-active rose-eye rose-chat; echo '{\"action\": \"show\"}' | calls/rose_eye.sh" ;;
  rollback) r "echo '$NEW' | sha256sum -c --quiet || { echo 'STOP: a file changed after R48; look first'; exit 1; }; for f in $FILES; do test -e \$f.pre-r48; done
systemctl --user stop rose-eye; trap 'systemctl --user start rose-eye' EXIT; rm -f \$EYE; for f in $FILES; do mv \$f.pre-r48 \$f; done; echo 'rolled back, the eye is closed'" ;;
  *) echo "usage: $0 preflight|try|install|verify|rollback" >&2; exit 2 ;;
esac
