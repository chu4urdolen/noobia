#!/bin/sh
# lynx-power-mode: Lynx's modes (Tom, 2026-11-23; debug mode Banshee, 2026-11-25).
#
#   lynx-power-mode active            start everything that is "Lynx"
#   lynx-power-mode debug             stop AI services; senses & tool lab stay active
#   lynx-power-mode saving [REASON]   stop it all; the screen shows START
#   lynx-power-mode status            print "active", "debug" or "saving <reason>"
#
# Power saving is the boot default and where the guards send her when she is
# too warm or her battery is low. Nothing here ever shuts Lynx down or
# reboots her. Always-on services (Wi-Fi, SSH, display, logs, charging,
# watchers, heat recorder, NRP daemon) are never touched.
set -u
MODE_FILE=/var/lib/noobia/power-mode
LOCK=/run/lynx/power-mode.lock
# Started in order, stopped in reverse.
SERVICES="lynx-bluetooth lynx-agent-worker noobia-autonomyd lynx-senses lynx-camera-sense lynx-radio lynx-rssi lynx-spectrum lynx-dushich-helper"
# Always on in both modes. lynx-noobd (Nexus's line to her) NEEDS lynx-media, so
# stopping media for power saving silently stopped noobd too (found 2026-11-25).
# lynx-haptic and lynx-flashlight provide core hardware actuation for UI and tools.
ALWAYS="lynx-mixer lynx-media lynx-noobd lynx-haptic lynx-flashlight"

say() { echo "LYNX_POWER_MODE $*"; /bin/busybox logger -t lynx-power-mode "$*" 2>/dev/null || true; }
# OpenRC counts a crashed service as started, so a plain "start" does nothing and
# it stays dead until the next boot (lynx-spectrum, heat event 2026-12-08 19:10).
# Clear the crashed state first; a running or stopped service is left as it is.
start_svc() {
    if rc-service "$1" status 2>&1 | grep -q crashed; then
        say "$1 had crashed: clearing it before start"
        rc-service "$1" zap >/dev/null 2>&1 || true
    fi
    rc-service "$1" start >/dev/null 2>&1 || say "could not start $1"
}

current() { cat "$MODE_FILE" 2>/dev/null || echo "saving unknown"; }

set_mode() {
    mkdir -p "$(dirname "$MODE_FILE")"
    printf '%s\n' "$1" > "$MODE_FILE.tmp" && mv "$MODE_FILE.tmp" "$MODE_FILE"
}

take_lock() {
    mkdir -p /run/lynx
    wait_count=0
    while ! mkdir "$LOCK" 2>/dev/null; do
        old=$(cat "$LOCK/pid" 2>/dev/null)
        if [ -n "$old" ] && kill -0 "$old" 2>/dev/null; then
            if [ "$wait_count" -ge 15 ]; then
                say "busy: another mode switch is running (pid $old)"; exit 3
            fi
            sleep 1
            wait_count=$((wait_count + 1))
        else
            rm -rf "$LOCK" && mkdir "$LOCK" 2>/dev/null && break
        fi
    done
    echo $$ > "$LOCK/pid"
    trap 'rm -rf "$LOCK"' EXIT
}

case "${1:-status}" in
    status)
        current ;;
    active)
        take_lock
        set_mode active
        if [ -f /run/lynx/debug-helper.pid ]; then
            kill "$(cat /run/lynx/debug-helper.pid 2>/dev/null)" 2>/dev/null || true
            rm -f /run/lynx/debug-helper.pid
        fi
        say "ACTIVE: starting $SERVICES"
        for s in $ALWAYS $SERVICES; do
            start_svc "$s"
        done
        say "ACTIVE: done" ;;
    debug)
        take_lock
        set_mode debug
        say "DEBUG: stopping AI services (worker, autonomyd); keeping senses active"
        for s in lynx-agent-worker noobia-autonomyd; do
            rc-service "$s" stop >/dev/null 2>&1 || say "could not stop $s"
        done
        for s in $ALWAYS lynx-bluetooth lynx-senses lynx-camera-sense lynx-radio lynx-rssi lynx-spectrum lynx-dushich-helper; do
            start_svc "$s"
        done
        if [ -x /usr/local/bin/lynx-debug-helper ]; then
            if ! [ -s /run/lynx/debug-helper.pid ] || ! kill -0 "$(cat /run/lynx/debug-helper.pid 2>/dev/null)" 2>/dev/null; then
                nohup /usr/local/bin/lynx-debug-helper --daemon </dev/null >/dev/null 2>&1 &
            fi
        fi
        say "DEBUG: done" ;;
    saving)
        shift
        reason=$(printf '%s' "${*:-manual}" | tr -cd 'A-Za-z0-9 .,:()%-' | cut -c1-60)
        case "$(current)" in saving*) set_mode "saving $reason"; say "already saving ($reason)"; exit 0;; esac
        take_lock
        set_mode "saving $reason"
        if [ -f /run/lynx/debug-helper.pid ]; then
            kill "$(cat /run/lynx/debug-helper.pid 2>/dev/null)" 2>/dev/null || true
            rm -f /run/lynx/debug-helper.pid
        fi
        # Immediate acoustic and audio silence under Principle 10
        killall -9 aplay flite 2>/dev/null || true
        say "SAVING ($reason): stopping services"
        for s in $(echo "$SERVICES" | tr ' ' '\n' | sed '1!G;h;$!d'); do
            rc-service "$s" stop >/dev/null 2>&1 || say "could not stop $s"
        done
        killall -9 aplay flite 2>/dev/null || true
        say "SAVING: done" ;;
    *)
        echo "usage: lynx-power-mode active|debug|saving [reason]|status" >&2; exit 2 ;;
esac
