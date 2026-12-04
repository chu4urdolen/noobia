log 'V55_HEALTH_READY; RETRYING_OPENRC_HANDOFF_NO_POWEROFF'
# V55 candidate based on the exact live V53 image. A failed handoff stays in
# BusyBox rescue and retries after a quiet interval.
#
# V44 powered Lynx off in three places: 3 failed health samples, the end of
# the 300 s observation window, and a failed HANDOFF_BEGIN record. On
# 2026-11-22/23 a refused hand-off (a hash mismatch, then a warm boot over
# the guard's 48 C limit) turned into a power-off at 300 s on every boot and
# finally a bootloader fastboot. Principle 10: never power off on stress.
#
# V55: the BusyBox rescue stays up (SSH reachable) for as long as it takes.
# - 3 consecutive health passes -> attempt the hand-off; if refused, wait
#   V55_RETRY_S and try again (e.g. after cooling below the guard limit).
# - failed health samples leave the existing RAM safety watchers in charge
#   and keep PID 1 in rescue.
# - no poweroff, no reboot, ever.
V55_RETRY_S=60
v44_failures=0
v44_passes=0
v55_next_attempt=0
v55_attempts=0
while :; do
    IFS=' ' read -r v40_uptime v40_unused < /proc/uptime || { $BB sleep 5; continue; }
    v40_uptime=${v40_uptime%%.*}
    case "$v40_uptime" in ''|*[!0-9]*) $BB sleep 5; continue;; esac
    # A rescue operator creates this RAM flag before restoring Alpine files.
    # It prevents an automatic handoff while the root is being repaired.
    if [ -e /run/lynx/restore-hold ]; then
        v44_passes=0
        $BB sleep 5
        continue
    fi
    if $BB sh /run/lynx/lynx-health-supervisor.sh --once > /run/lynx/v44-postcheck.log 2>&1; then
        v44_failures=0
        v44_passes=$((v44_passes+1))
        if [ "$v44_passes" -ge 3 ] && [ "$v40_uptime" -ge "$v55_next_attempt" ]; then
            v55_attempts=$((v55_attempts+1))
            # A refused attempt leaves /run/lynx/persistent-alpine behind (and
            # may leave binds or the disk mounted); the hand-off refuses to
            # start while either exists, so clear them before retrying.
            if [ "$v55_attempts" -gt 1 ]; then
                for v55_point in run dev sys proc; do
                    $BB umount /run/lynx/persistent-alpine/$v55_point 2>/dev/null || true
                done
                $BB umount /run/lynx/persistent-alpine 2>/dev/null || true
                $BB rmdir /run/lynx/persistent-alpine 2>/dev/null || true
            fi
            lynx_bootdiag_append HANDOFF_BEGIN || log 'V55_HANDOFF_BEGIN_RECORD_FAILED; CONTINUING'
            if [ -r /etc/lynx/persistent-openrc-handoff.sh ] &&
               . /etc/lynx/persistent-openrc-handoff.sh; then
                exec </dev/null 1>>/run/lynx/openrc-pid1-stdout.log 2>>/run/lynx/openrc-pid1-stderr.log
                lynx_persistent_openrc_handoff      # exec's openrc-init on success
            fi
            log "V55_LOCAL_OPENRC_REFUSED attempt=$v55_attempts; RESCUE_STAYS_UP; RETRY_IN_${V55_RETRY_S}S"
            lynx_bootdiag_append HANDOFF_REFUSED || true
            v55_next_attempt=$((v40_uptime + V55_RETRY_S))
            v44_passes=0
        fi
    else
        v44_failures=$((v44_failures+1))
        v44_passes=0
        log "V55_POSTCHECK_SAMPLE_FAILED count=$v44_failures; QUIESCE_NOT_POWEROFF"
    fi
    $BB sleep 5
done
