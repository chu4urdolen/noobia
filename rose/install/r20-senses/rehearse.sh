#!/bin/bash
# Rehearsal of R20 on any Linux machine: throwaway homes, a pretend systemctl, the real on_syra.sh. Install, a failure at two steps, rollback.
set -euo pipefail
cd "${NOOBIA:-/noobia}"; P=$PWD/rose/install/r20-senses; OLD=b27a6139
W=$(mktemp -d); mkdir "$W/bin"
cat > "$W/bin/systemctl" <<'S'
#!/bin/bash
# running services are files in $RUN; autonomyd saves her store when it stops, as the real one does
shift; verb=$1; shift; names=(); for a in "$@"; do case $a in -*) ;; *) names+=("${a%.service}");; esac; done
[ "$verb" = "${FAIL_VERB:-}" ] && [ ! -e "$RUN/failed" ] && { touch "$RUN/failed"; exit 1; }
for n in "${names[@]}"; do case $verb in
  start|enable|restart) touch "$RUN/$n"; echo "$verb $n" >> "$RUN/log";;
  stop|disable) if [ "$n" = rose-autonomyd ] && [ -e "$RUN/$n" ]; then sed -i 's/"hits": 0/"hits": 7/' "$HOME/.local/state/rose-autonomy/patterns.json"; fi
    if [ -e "$RUN/$n" ]; then mv "$RUN/$n" "$RUN/.stopped-$n"; fi;;
  is-active|is-enabled) [ -e "$RUN/$n" ] || exit 3;; esac; done
exit 0
S
cat > "$W/bin/cp" <<'S'
#!/bin/bash
# the disk is full in the middle of one backup
for last in "$@"; do :; done
if [ -n "${FAIL_CP:-}" ] && [[ $last == *"$FAIL_CP".pre-r20* ]]; then printf '{"sto' > "$last"; exit 1; fi
exec /usr/bin/cp "$@"
S
printf '#!/bin/bash\nexit 0\n' > "$W/bin/systemd-analyze"; chmod +x "$W/bin/"*; export PATH=$W/bin:$PATH
fresh() {
  H=$(mktemp -d -p "$W"); export HOME=$H RUN=$H/run T=$H/rose_tools C=$H/senses STAGE=$H/stage WAIT=0
  mkdir -p "$RUN" "$T/autonomy" "$T/calls" "$HOME/.config/systemd/user" "$HOME/.config/rose-chat" "$HOME/.local/state/rose-autonomy" "$STAGE"
  mkdir -p "$T/reflex" "$T/chatbot"; cp rose/chatbot/server.py "$T/chatbot/"
  for f in senses.py patterns.json; do git show "$OLD:rose/autonomy/$f" > "$T/autonomy/$f"; done
  for f in autonomy/rose_aigel_adapter.py reflex/reflexd.py; do git show "65fde025:rose/$f" > "$T/$f"; done
  cp "$T/autonomy/patterns.json" "$HOME/.local/state/rose-autonomy/patterns.json"; touch "$HOME/.config/rose-chat/autonomy.disable" "$RUN/rose-autonomyd" "$RUN/rose-senses" "$RUN/rose-reflexd"
  "$P/packet.sh" stage "$STAGE"; SUMS=$(cd "$STAGE" && sha256sum autonomy/*.py autonomy/patterns.json reflex/*.py calls/*); export SUMS
}
tree() { (cd "$HOME" && find . -type f ! -path './stage/*' ! -path './run/*' ! -path '*__pycache__*' ! -path '*state*' -print0 | sort -z | xargs -0 sha256sum); }
count() { python3 -c 'import json,os;print(len(json.load(open(os.environ["HOME"]+"/.local/state/rose-autonomy/patterns.json"))["store"]))'; }
fresh; before=$(tree); n=$(count)
bash "$P/on_syra.sh" install; [ "$(count)" -gt "$n" ]
grep -q '"hits": 7' "$HOME/.local/state/rose-autonomy/patterns.json"          # what she counted until the stop was kept
sed -i 's/Your body Syra is hot,/My body is hot,/' "$HOME/.local/state/rose-autonomy/patterns.json"      # her own later change
bash "$P/on_syra.sh" rollback; [ "$(tree)" = "$before" ]; [ "$(count)" = "$n" ]; grep -q 'My body is hot' "$HOME/.local/state/rose-autonomy/patterns.json"
[ "$(grep -c 'restart rose-reflexd' "$RUN/log")" = 2 ]
echo 'OK install and rollback: her counts and her own change survive'
for verb in daemon-reload start restart; do fresh; if FAIL_VERB=$verb bash "$P/on_syra.sh" install; then echo "should have failed"; exit 1; fi
  [ "$(tree)" = "$before" ]; [ "$(count)" = "$n" ]; [ -e "$RUN/rose-autonomyd" ]; [ -e "$RUN/rose-senses" ]; grep -q "restart rose-reflexd" "$RUN/log"; echo "OK a failure at '$verb' puts everything back"; done
live() { python3 -c 'import json,os;json.load(open(os.environ["HOME"]+"/.local/state/rose-autonomy/patterns.json"))'; }
for file in rose-autonomy/patterns.json autonomy/patterns.json autonomy/senses.py; do fresh
  if FAIL_CP=$file bash "$P/on_syra.sh" install; then echo "should have failed"; exit 1; fi
  live; [ "$(tree)" = "$before" ]; [ "$(count)" = "$n" ]; [ -z "$(find "$HOME" -name '*.pre-r20*')" ]; echo "OK a backup of $file cut off halfway never replaces the good file"; done
fresh; mv "$HOME/.config/rose-chat/autonomy.disable" "$RUN/"; if bash "$P/on_syra.sh" install; then exit 1; fi; [ ! -e "$C" ]; echo 'OK refuses while she is not paused'
fresh; : > "$T/chatbot/server.py"; if bash "$P/on_syra.sh" install; then exit 1; fi; [ ! -e "$C" ]; echo 'OK refuses before R21'
fresh; bash "$P/on_syra.sh" install >/dev/null; touch "$HOME/.config/rose-chat/autonomy.rest"; if bash "$P/on_syra.sh" rollback; then exit 1; fi; [ -e "$T/autonomy/quiet_time.py" ]; echo 'OK no rollback while she rests by her own wish'
fresh; bash "$P/on_syra.sh" install >/dev/null; touch "$RUN/rose-radio-senses"; if FAIL_VERB=disable bash "$P/on_syra.sh" radios-off; then exit 1; fi; echo 'OK radios-off does not claim success after a failure'
echo "the throwaway homes are in $W"
