#!/bin/sh
# Lynx GNSS kernel modules (Item 16): connscp -> gps_scp -> gps_pwr -> gps_drv_dl_v050.
# On-demand only (NOT enabled at boot by default to avoid idle RF power draw).
# Safe, reversible, Principle-10 compliant (thermal + battery gate before load).
set -eu

DISABLE_FLAG=${LYNX_GNSS_DISABLE:-/etc/lynx/gnss.disable}
STATE_FILE=${LYNX_GNSS_STATE:-/run/lynx/gnss-modules.state}
MOD_DIR=${LYNX_GNSS_MOD_DIR:-/lib/modules/$(uname -r)}
PROC_MODULES=${LYNX_PROC_MODULES:-/proc/modules}
GAUGE_SNAPSHOT=${LYNX_GAUGE_SNAPSHOT:-/sys/bus/i2c/devices/7-0055/battery_snapshot}
DEV_ROOT=${LYNX_DEV_ROOT:-/dev}
MIN_CAPACITY=${LYNX_GNSS_MIN_CAPACITY:-35}
MAX_BATT_TEMP=${LYNX_GNSS_MAX_BATT_TEMP:-40000}
INSMOD_TIMEOUT_S=${LYNX_INSMOD_TIMEOUT_S:-10}

log() {
    printf 'lynx-gnss-modules: %s\n' "$*" >&2
}

write_state() {
    mkdir -p "$(dirname "$STATE_FILE")"
    printf '%s\n' "$*" > "${STATE_FILE}.tmp"
    mv "${STATE_FILE}.tmp" "$STATE_FILE"
}

bounded_insmod() {
    mod_path=$1
    if command -v timeout >/dev/null 2>&1; then
        timeout -k 2 "$INSMOD_TIMEOUT_S" insmod "$mod_path"
    else
        insmod "$mod_path"
    fi
}

check_battery_gate() {
    [ -r "$GAUGE_SNAPSHOT" ] || { gate_reason="gauge_unreadable"; return 1; }
    snap=$(cat "$GAUGE_SNAPSHOT" 2>/dev/null) || { gate_reason="gauge_read_failed"; return 1; }
    for field in temperature_error voltage_error current_error capacity_error; do
        printf '%s\n' "$snap" | grep -Fxq "${field}=0" || { gate_reason="gauge_${field}"; return 1; }
    done
    temp=$(printf '%s\n' "$snap" | sed -n 's/^temperature_millidegrees_celsius=//p')
    cap=$(printf '%s\n' "$snap" | sed -n 's/^capacity_percent=//p')
    case "$temp:$cap" in *[!0-9:]*|'':*|*:'') gate_reason="gauge_invalid_numbers"; return 1 ;; esac
    [ "$cap" -ge "$MIN_CAPACITY" ] || { gate_reason="battery_low_${cap}pct"; return 1; }
    [ "$temp" -le "$MAX_BATT_TEMP" ] || { gate_reason="battery_warm_${temp}mC"; return 1; }
    return 0
}

load_one() {
    mod_name=$1
    mod_file=$2
    if grep -q "^${mod_name} " "$PROC_MODULES" 2>/dev/null; then
        return 0
    fi
    if [ ! -r "$MOD_DIR/$mod_file" ]; then
        write_state "status=failed reason=missing_${mod_file}"
        log "missing $MOD_DIR/$mod_file"
        return 1
    fi
    if ! bounded_insmod "$MOD_DIR/$mod_file"; then
        write_state "status=failed reason=insmod_${mod_name}"
        log "insmod $mod_file failed"
        return 1
    fi
    if ! grep -q "^${mod_name} " "$PROC_MODULES" 2>/dev/null; then
        write_state "status=failed reason=absent_after_insmod_${mod_name}"
        log "$mod_name absent from $PROC_MODULES after insmod"
        return 1
    fi
    return 0
}

do_start() {
    if [ -e "$DISABLE_FLAG" ]; then
        write_state "status=disabled flag=$DISABLE_FLAG"
        log "disabled by $DISABLE_FLAG; skipping GNSS modules"
        return 0
    fi

    for req in conninfra connadp scp mtk_tinysys_ipi; do
        if ! grep -q "^${req} " "$PROC_MODULES" 2>/dev/null; then
            write_state "status=skipped reason=missing_dep_${req}"
            log "prerequisite module $req not loaded; skipping GNSS modules"
            return 0
        fi
    done

    gate_reason=""
    if ! check_battery_gate; then
        write_state "status=refused reason=$gate_reason"
        log "power/thermal gate refused GNSS load: $gate_reason"
        return 1
    fi

    # Strict dependency order (verified in Oct/Nov v50/v52/v53 GNSS trials):
    load_one connscp connscp.ko || return 1
    load_one gps_scp gps_scp.ko || return 1
    load_one gps_pwr gps_pwr.ko || return 1
    load_one gps_drv_dl_v050 gps_drv_dl_v050.ko || return 1

    nodes=""
    for node in gpsdl0 gpsdl1 gps_emi gps_pwr gps2scp; do
        if [ -e "$DEV_ROOT/$node" ]; then
            nodes="${nodes:+$nodes,}$node"
        fi
    done
    write_state "status=ready modules=loaded nodes=${nodes:-none}"
    log "ready: modules=loaded nodes=${nodes:-none}"
}

do_status() {
    loaded=""
    for m in connscp gps_scp gps_pwr gps_drv_dl_v050; do
        if grep -q "^${m} " "$PROC_MODULES" 2>/dev/null; then
            loaded="${loaded:+$loaded,}$m"
        fi
    done
    disabled=no
    [ -e "$DISABLE_FLAG" ] && disabled=yes || true
    printf 'disabled=%s loaded=%s\n' "$disabled" "${loaded:-none}"
}

case "${1:-}" in
    --start)  do_start ;;
    --status) do_status ;;
    *)
        printf 'Usage: %s --start|--status\n' "$0" >&2
        exit 2
        ;;
esac
