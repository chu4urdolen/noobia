#!/bin/sh
# Load Lynx's verified display and touch modules from Alpine's persistent root.
# Check the actual kernel, display modules, panel, and touch interfaces.
set -eu

ROOT=/var/lib/lynx-display/modules
LIST=/var/lib/lynx-display/modules.list
KERNEL=5.10.149-android12-9-o-g311738fbb5a8
PANEL_MATCH=oplus22823_tm_nt37705_fhd_dsi_cmd-synaptics-s3910

verify_files() {
    [ "$(uname -r)" = "$KERNEL" ]
    [ -r "$LIST" ]
    [ -d "$ROOT" ]
    while read -r filename module digest; do
        [ -n "$filename" ] || continue
        case "$filename:$module:$digest" in
            *[!a-zA-Z0-9_.:-]*) echo "invalid module manifest entry" >&2; return 1 ;;
        esac
        [ -r "$ROOT/$filename" ] || { echo "missing $filename" >&2; return 1; }
        [ "$(sha256sum "$ROOT/$filename" | cut -c1-64)" = "$digest" ] || {
            echo "hash mismatch $filename" >&2
            return 1
        }
    done < "$LIST"
    [ -x /usr/local/bin/lynx-status-display ]
    [ -x /usr/local/bin/lynx-portrait-display ]
    [ -x /usr/local/bin/lynx-displayctl ]
    [ -r /var/lib/lynx-display/frames/manifest.json ]
    [ -r /var/lib/lynx-display/frames.sha256 ]
    (cd /var/lib/lynx-display/frames && sha256sum -c \
      /var/lib/lynx-display/frames.sha256 >/dev/null)
}

check_hardware_health() {
    # A brief Wi-Fi or unrelated service transition must not abort a verified
    # module load halfway through the display stack. The service still checks
    # full Alpine health before and after startup.
    /usr/local/bin/lynx-status | /usr/bin/python3 -c '
import json, sys
s = json.load(sys.stdin)
b = s["battery"]
t = s["thermal"]["max_mC"]
ok = (b["gauge_type"] == 42495 and
      all(value == 0 for value in b["read_errors"].values()) and
      (__import__("os").path.exists("/etc/lynx/power-thermal-guard.disable") or (
       b["capacity_percent"] is not None and b["capacity_percent"] > 20 and
       b["temperature_mC"] is not None and 0 < b["temperature_mC"] < 40000 and
       t is not None and t < 55000)) and
      s["root_filesystem"]["ext4_errors_count"] == 0)
if not ok:
    print("display hardware guard failed", file=sys.stderr)
sys.exit(0 if ok else 1)
'
}

load_modules() {
    while read -r filename module digest; do
        [ -n "$filename" ] || continue
        if grep -q "^$module " /proc/modules; then
            echo "already loaded: $module"
            continue
        fi
        if [ "$module" = oplus_bsp_tp_custom ]; then
            /bin/busybox timeout 20 /sbin/insmod "$ROOT/$filename" \
                "dsi_display0=$PANEL_MATCH"
        else
            /bin/busybox timeout 20 /sbin/insmod "$ROOT/$filename"
        fi
        grep -q "^$module " /proc/modules || {
            echo "module absent after load: $module" >&2
            return 1
        }
        echo "module present: $module"
        check_hardware_health
        echo "loaded: $module"
        if [ "$module" = oplus22823_tm_nt37705_fhd_dsi_cmd ] && \
           [ ! -L /sys/bus/platform/devices/14017000.dsi/driver ]; then
            printf '%s' 14017000.dsi > /sys/bus/platform/drivers/mtk-dsi/bind
            [ -c /dev/dri/card0 ]
        fi
    done < "$LIST"
}

# The touchpanel is found by name: its input slot depends on driver load order
# (2026-12-14: a boot at the 20% reserve delayed the display, the keypad took
# input0, and every display start failed although the panel was fine).
touch_event() {
    for input in /sys/class/input/input*; do
        [ "$(cat "$input/name" 2>/dev/null)" = touchpanel ] || continue
        for event in "$input"/event*; do
            [ -e "$event" ] && { echo "/dev/input/${event##*/}"; return 0; }
        done
    done
    return 1
}

status() {
    [ "$(uname -r)" = "$KERNEL" ]
    [ -c /dev/dri/card0 ]
    [ "$(cat /sys/class/drm/card0-DSI-1/status)" = connected ]
    touch=$(touch_event)
    [ -c "$touch" ]
    /usr/local/bin/lynx-status --assert-ready >/dev/null
    echo "display and touch ready"
}

case "${1:-}" in
    --check-files) verify_files ;;
    --start)
        verify_files
        load_modules
        status
        ;;
    --status)
        status
        ;;
    *) echo "usage: $0 --check-files|--start|--status" >&2; exit 2 ;;
esac
