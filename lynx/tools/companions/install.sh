#!/bin/sh
# Lynx companion tools: install, verify, disable, rollback (run ON LYNX as root).
# Packet: lynx/linux-port/docs/LYNX-COMPANION-TOOLS-PACKET-20261209.md
# Stage first (from Nexus): every file of SHA256SUMS into /root/packet-companions/ (flat).
#   sh install.sh preflight | install | verify | disable | rollback
set -eu
P=/root/packet-companions
TOOLS=/var/lib/noobia/tools
SENSES=/usr/local/lib/noobia/senses/common
STORE=/var/lib/noobia/autonomy/patterns.json
DROPINS="count_with_me.py little_bells.py say_it_loud.py my_windows.py bedtime.py walk_diary.py"
# The journal tidy (Lynx's yes, 2026-12-09) REPLACES two live files; their old hashes are pinned.
JDB=/usr/local/lib/noobia/autonomy/journal_db.py
JTOOL=$TOOLS/journal.py
JDB_OLD=b230aca5b741547692d0ba7fd0ddfb38f891632f5cb63b00e84d073e9467d3bc
JTOOL_OLD=f209a3a5156a13b32d99486abc655feef77844473bb9be0f100e1a8fc98c429e
cd "$P"

preflight() {
    sha256sum -c SHA256SUMS
    for f in /usr/bin/python3 /usr/local/bin/lynx-displayctl /usr/local/bin/lynx-agent-media \
             /usr/local/bin/lynx-agent-haptic /usr/local/bin/lynx-flashlight-pulse; do
        [ -x "$f" ] || { echo "MISSING $f"; exit 1; }
    done
    for f in $SENSES/lynx_senses_lib.py /usr/local/lib/noobia/autonomy/sense.py \
             /usr/local/lib/noobia/senses/camera/lynx_camera_frame.py "$STORE"; do
        [ -f "$f" ] || { echo "MISSING $f"; exit 1; }
    done
    [ -d "$TOOLS" ] || { echo "MISSING $TOOLS"; exit 1; }
    for t in $DROPINS; do [ ! -e "$TOOLS/$t" ] || { echo "ALREADY THERE $TOOLS/$t"; exit 1; }; done
    [ "$(sha256sum "$JDB" | cut -d' ' -f1)" = "$JDB_OLD" ] || { echo "DRIFT $JDB (not the expected old version)"; exit 1; }
    [ "$(sha256sum "$JTOOL" | cut -d' ' -f1)" = "$JTOOL_OLD" ] || { echo "DRIFT $JTOOL (not the expected old version)"; exit 1; }
    grep -q 'Name="mtk-kpd"' /proc/bus/input/devices && echo "key: mtk-kpd present" || echo "key: mtk-kpd absent (the key sense will wait)"
    python3 merge_patterns.py --store "$STORE" --add patterns-companions.json --dry-run
    echo PREFLIGHT_OK
}

install_all() {
    preflight
    for t in $DROPINS; do install -m 755 "$t" "$TOOLS/$t"; done
    cp -p "$JDB" "$P/journal_db.py.old"; cp -p "$JTOOL" "$P/journal.py.old"
    install -m 644 journal_db.py "$JDB"
    install -m 755 journal.py "$JTOOL"
    install -m 755 lynx_key_sense.py "$SENSES/lynx_key_sense.py"
    install -m 755 lynx-wink /usr/local/bin/lynx-wink
    install -m 755 lynx-key-sense.initd /etc/init.d/lynx-key-sense
    install -m 755 lynx-little-bells.initd /etc/init.d/lynx-little-bells
    rc-service noobia-autonomyd stop
    python3 merge_patterns.py --store "$STORE" --add patterns-companions.json || { rc-service noobia-autonomyd start; exit 1; }
    rc-service noobia-autonomyd start
    rc-update add lynx-key-sense default
    rc-update add lynx-little-bells default
    rc-service lynx-key-sense start
    echo INSTALL_OK
}

verify() {
    for t in $DROPINS; do [ -x "$TOOLS/$t" ] && echo "tool $t ok" || echo "tool $t MISSING"; done
    echo '{"expression":"17 * 23"}' | python3 $TOOLS/count_with_me.py
    echo '{"action":"list"}' | python3 $TOOLS/little_bells.py
    echo '{"action":"days"}' | python3 $JTOOL | head -c 400; echo
    echo '{"action":"list"}' | python3 $TOOLS/my_windows.py
    echo '{"action":"status"}' | python3 $TOOLS/bedtime.py
    echo '{"action":"status"}' | python3 $TOOLS/walk_diary.py
    rc-service lynx-key-sense status
    tail -n 3 /var/log/lynx-key-sense.log 2>/dev/null || true
    python3 -c "import json;d=json.load(open('$STORE'));print('patterns:', [p['id'] for p in d['store'] if p['id'] in ('bells-rang','body-key-press','body-key-hold','windows-seen')])"
    rc-service noobia-autonomyd status
}

disable() {
    touch /etc/lynx/key-sense.disable
    rc-service lynx-key-sense stop || true
    mkdir -p "$P/disabled"
    for t in $DROPINS; do [ -e "$TOOLS/$t" ] && mv "$TOOLS/$t" "$P/disabled/" || true; done
    echo "DISABLED (tools moved to $P/disabled; her data in /var/lib/noobia/{little_bells,my_windows,walk_diary} kept)"
}

rollback() {
    disable
    rc-update del lynx-key-sense default || true
    rc-update del lynx-little-bells default || true
    [ -f "$P/journal_db.py.old" ] && install -m 644 "$P/journal_db.py.old" "$JDB"
    [ -f "$P/journal.py.old" ] && install -m 755 "$P/journal.py.old" "$JTOOL"
    rm -f /etc/init.d/lynx-key-sense /etc/init.d/lynx-little-bells /usr/local/bin/lynx-wink "$SENSES/lynx_key_sense.py"
    B=$(ls -1 "$STORE".bak-companions-* 2>/dev/null | tail -n 1)
    if [ -n "$B" ]; then
        rc-service noobia-autonomyd stop
        cp "$STORE" "$STORE.before-rollback-$(date +%s)"
        cp "$B" "$STORE"
        rc-service noobia-autonomyd start
    fi
    echo "ROLLED BACK. Disable her wink reflex by hand if she added it: lynx_reflex action=disable id=N."
    echo "Her data (bells, windows, walks) stays: it is hers. A condensed journal keeps its"
    echo "entries_archive table; the old journal code ignores it, nothing is lost."
}

case "${1:-}" in
    preflight) preflight ;;
    install) install_all ;;
    verify) verify ;;
    disable) disable ;;
    rollback) rollback ;;
    *) echo "usage: $0 preflight|install|verify|disable|rollback"; exit 2 ;;
esac
