# Read-only prerequisite for the supervised CPU-frequency stage.
# 65C cutoff per Noob's explicit directive (never abort/reboot at 40-50C).
lynx_cpu_temperature_guard() {
    cpu_samples=0
    soc_samples=0
    cpu_highest=0
    cpu_hot=0
    for p in /sys/class/thermal/thermal_zone*; do
        [ -r "$p/type" ] || continue
        IFS= read -r kind < "$p/type" || return 2
        case "$kind" in soc_max|cpu_*) ;; *) continue ;; esac
        IFS= read -r value < "$p/temp" || return 2
        case "$value" in ''|*[!0-9]*) return 2 ;; esac
        [ "$value" -gt 0 ] && [ "$value" -le 125000 ] || return 2
        [ "$value" -lt 65000 ] || cpu_hot=1
        [ "$value" -le "$cpu_highest" ] || cpu_highest=$value
        case "$kind" in soc_max) soc_samples=$((soc_samples+1)) ;; cpu_*) cpu_samples=$((cpu_samples+1)) ;; esac
    done
    [ "$soc_samples" = 1 ] && [ "$cpu_samples" -ge 2 ] || return 2
    [ "$cpu_hot" = 0 ] || return 1
    printf 'CPU_TEMPERATURE_GUARD_OK max_millidegrees=%s cpu_samples=%s\n' "$cpu_highest" "$cpu_samples"
}
