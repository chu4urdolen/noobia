#!/bin/sh
# lynx_quiescence_recover.sh — T2 Principle 10 Recovery Guard for Lynx.
#
# When a thermal or battery guard places Lynx into `lynx-power-mode saving <reason>`,
# this watcher waits patiently until battery and thermal readings return to safe
# hysteresis levels for READS_TO_ACT consecutive samples, then calls
# `lynx-power-mode active` so Lynx wakes up cleanly ("coming up for air") instead
# of staying stuck silent forever.
#
# Safety invariants:
# - NEVER overrides `saving manual`, `saving boot`, `debug`, or `active`.
# - NEVER calls reboot, poweroff, halt, or shutdown (Principle 10).
# - NEVER writes to /sys/class/thermal/cooling_device* (leaves cooling_watch intact).
# - Disable switch: /etc/lynx/quiescence-recover.disable
set -u

POWER_MODE_FILE=${LYNX_POWER_MODE_FILE:-/var/lib/noobia/power-mode}
POWER_MODE_CMD=${LYNX_POWER_MODE_CMD:-/usr/local/bin/lynx-power-mode}
BATTERY_SNAPSHOT=${LYNX_BATTERY_SNAPSHOT:-/sys/bus/i2c/devices/7-0055/battery_snapshot}
THERMAL_ROOT=${LYNX_THERMAL_ROOT:-/sys/class/thermal}
DISABLE_FILE=${LYNX_QUIESCENCE_DISABLE:-/etc/lynx/quiescence-recover.disable}
INTERVAL=${LYNX_QUIESCENCE_INTERVAL:-10}
READS_TO_ACT=${LYNX_QUIESCENCE_READS:-10}

# Safe hysteresis thresholds for returning to active mode
MIN_CAP_CHARGING=${LYNX_RECOVER_MIN_CAP_CHARGING:-20}
MIN_CAP_DISCHARGING=${LYNX_RECOVER_MIN_CAP_DISCHARGING:-25}
MIN_CHARGE_MA=${LYNX_RECOVER_MIN_CHARGE_MA:-50}
MAX_BAT_TEMP_MC=${LYNX_RECOVER_MAX_BAT_TEMP_MC:-40000}
MAX_SOC_TEMP_MC=${LYNX_RECOVER_MAX_SOC_TEMP_MC:-55000}

log() {
    echo "LYNX_QUIESCENCE_RECOVER $*"
    if command -v logger >/dev/null 2>&1; then
        logger -t lynx-quiescence-recover "$*" 2>/dev/null || true
    fi
}

is_guard_saving() {
    [ -r "$POWER_MODE_FILE" ] || return 1
    mode=$(cat "$POWER_MODE_FILE" 2>/dev/null | head -n 1)
    case "$mode" in
        "saving manual"|"saving manual "*|"saving boot"|"saving boot "*)
            return 1 ;;
        "saving too warm"*|"saving low_capacity"*|"saving critical_capacity"*|\
        "saving charging_temperature"*|"saving no_charge_progress"*|\
        "saving gauge_unavailable"*|"saving battery"*|"saving thermal"*)
            return 0 ;;
        *)
            return 1 ;;
    esac
}

read_battery_ok() {
    [ -r "$BATTERY_SNAPSHOT" ] || return 1
    snap=$(cat "$BATTERY_SNAPSHOT" 2>/dev/null) || return 1
    cap=$(printf '%s\n' "$snap" | sed -n 's/^capacity_percent=//p' | head -n 1)
    cur=$(printf '%s\n' "$snap" | sed -n 's/^gauge_current_ma_signed=//p' | head -n 1)
    bt=$(printf '%s\n' "$snap" | sed -n 's/^temperature_millidegrees_celsius=//p' | head -n 1)
    ce=$(printf '%s\n' "$snap" | sed -n 's/^capacity_error=//p' | head -n 1)
    te=$(printf '%s\n' "$snap" | sed -n 's/^temperature_error=//p' | head -n 1)
    [ "${ce:-1}" = 0 ] && [ "${te:-1}" = 0 ] || return 1
    case "$cap" in ''|*[!0-9]*) return 1 ;; esac
    case "$bt" in ''|*[!0-9]*) return 1 ;; esac
    cur_digits=${cur#-}
    case "$cur_digits" in ''|*[!0-9]*) return 1 ;; esac
    [ "$bt" -gt 0 ] && [ "$bt" -le "$MAX_BAT_TEMP_MC" ] || return 1
    if [ "$cap" -ge "$MIN_CAP_DISCHARGING" ]; then
        return 0
    fi
    if [ "$cap" -ge "$MIN_CAP_CHARGING" ] && [ "$cur" -ge "$MIN_CHARGE_MA" ]; then
        return 0
    fi
    return 1
}

read_thermal_ok() {
    count=0
    maximum=0
    for zone in "$THERMAL_ROOT"/thermal_zone*; do
        [ -r "$zone/type" ] && [ -r "$zone/temp" ] || continue
        kind=$(cat "$zone/type" 2>/dev/null) || continue
        case "$kind" in soc_max|cpu_*) ;; *) continue ;; esac
        val=$(cat "$zone/temp" 2>/dev/null) || return 1
        case "$val" in ''|*[!0-9]*) return 1 ;; esac
        [ "$val" -gt 0 ] || return 1
        count=$((count + 1))
        [ "$val" -le "$maximum" ] || maximum=$val
    done
    [ "$count" -ge 1 ] || return 1
    [ "$maximum" -le "$MAX_SOC_TEMP_MC" ]
}

check_once() {
    if [ -e "$DISABLE_FILE" ]; then
        echo "LYNX_QUIESCENCE_RECOVER disabled"
        return 0
    fi
    if ! is_guard_saving; then
        echo "LYNX_QUIESCENCE_RECOVER idle (not in guard saving mode)"
        return 0
    fi
    if read_battery_ok && read_thermal_ok; then
        echo "LYNX_QUIESCENCE_RECOVER ready_to_recover"
        return 0
    else
        echo "LYNX_QUIESCENCE_RECOVER still_waiting"
        return 1
    fi
}

case "${1:-}" in
    --once)
        check_once
        exit $?
        ;;
    --watch)
        healthy=0
        while :; do
            if [ -e "$DISABLE_FILE" ] || ! is_guard_saving; then
                healthy=0
            elif read_battery_ok && read_thermal_ok; then
                healthy=$((healthy + 1))
                log "healthy_sample=$healthy/$READS_TO_ACT"
                if [ "$healthy" -ge "$READS_TO_ACT" ]; then
                    log "RECOVERING: conditions safe for $healthy samples; switching to active"
                    if [ -x "$POWER_MODE_CMD" ]; then
                        "$POWER_MODE_CMD" active >/dev/null 2>&1 || log "WARN: power-mode active returned non-zero"
                    fi
                    healthy=0
                fi
            else
                if [ "$healthy" -gt 0 ]; then
                    log "reset healthy counter (conditions no longer safe)"
                fi
                healthy=0
            fi
            sleep "$INTERVAL"
        done
        ;;
    *)
        echo "usage: lynx_quiescence_recover.sh --once|--watch" >&2
        exit 2
        ;;
esac
