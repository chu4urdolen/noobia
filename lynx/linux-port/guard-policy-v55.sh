#!/bin/sh
# RAM watcher policy. Never execute guards.conf: it is data, not shell code.
# Before Alpine is mounted, use the conservative defaults baked into the image.
lynx_guard_policy() {
    guard_battery_stop=60000
    guard_thermal_stop=65000
    guard_thermal_ceiling=75000
    guard_cooling_release=60000
    guard_battery_low=5
    guard_reads_to_act=10
    policy_root=/run/lynx/persistent-alpine
    [ -e "$policy_root/etc/alpine-release" ] || return 0
    policy_file=$policy_root/etc/lynx/guards.conf
    [ -r "$policy_file" ] || return 1
    policy_seen=':'
    while IFS='=' read -r policy_key policy_value || [ -n "$policy_key$policy_value" ]; do
        case "$policy_key" in ''|'#'*) continue;; esac
        case "$policy_key" in
            BATTERY_STOP_MILLIDEG|THERMAL_STOP_MILLIDEG|THERMAL_HARD_CEILING_MILLIDEG|COOLING_RELEASE_MILLIDEG|BATTERY_LOW_PERCENT|READS_TO_ACT) ;;
            *) continue;;
        esac
        case "$policy_seen" in *":$policy_key:"*) return 1;; esac
        policy_seen="$policy_seen$policy_key:"
        case "$policy_value" in ''|*[!0-9]*) return 1;; esac
        case "$policy_key" in
            BATTERY_STOP_MILLIDEG) guard_battery_stop=$policy_value;;
            THERMAL_STOP_MILLIDEG) guard_thermal_stop=$policy_value;;
            THERMAL_HARD_CEILING_MILLIDEG) guard_thermal_ceiling=$policy_value;;
            COOLING_RELEASE_MILLIDEG) guard_cooling_release=$policy_value;;
            BATTERY_LOW_PERCENT) guard_battery_low=$policy_value;;
            READS_TO_ACT) guard_reads_to_act=$policy_value;;
        esac
    done < "$policy_file"
    for policy_required in BATTERY_STOP_MILLIDEG THERMAL_STOP_MILLIDEG THERMAL_HARD_CEILING_MILLIDEG BATTERY_LOW_PERCENT READS_TO_ACT; do
        case "$policy_seen" in *":$policy_required:"*) ;; *) return 1;; esac
    done
    [ "$guard_battery_stop" -ge 40000 ] && [ "$guard_battery_stop" -le 65000 ] &&
    [ "$guard_thermal_stop" -ge 45000 ] && [ "$guard_thermal_stop" -le 75000 ] &&
    [ "$guard_thermal_ceiling" -ge "$guard_thermal_stop" ] && [ "$guard_thermal_ceiling" -le 90000 ] &&
    [ "$guard_cooling_release" -ge 35000 ] && [ "$guard_cooling_release" -lt "$guard_thermal_stop" ] &&
    [ "$guard_battery_low" -ge 1 ] && [ "$guard_battery_low" -le 20 ] &&
    [ "$guard_reads_to_act" -ge 1 ] && [ "$guard_reads_to_act" -le 20 ]
}
