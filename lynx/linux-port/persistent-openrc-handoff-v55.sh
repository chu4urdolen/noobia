#!/bin/sh
# Locally armed, guarded BusyBox PID 1 -> persistent Alpine/OpenRC handoff.
# Refusal leaves PID 1 in the BusyBox rescue; the boot tail retries when safe.
lynx_persistent_openrc_handoff() {
    LYNX_OPENRC_AUTHORITY=local /bin/busybox sh /etc/lynx/openrc-handoff-guard.sh --check > /run/lynx/openrc-guard-last.log 2>&1 || {
        log 'PERSISTENT_OPENRC_SAFETY_GUARD_REFUSED'
        $BB cat /run/lynx/openrc-guard-last.log >> /run/lynx/boot.log
        return 2
    }
    $BB grep -Fx 'PARTNAME=userdata' /sys/class/block/sdc85/uevent >/dev/null || return 1
    [ "$(cat /sys/class/block/sdc85/size)" = 466026432 ] || return 1
    [ -b /dev/sdc85 ] || return 1
    ! $BB grep -Eq '^/dev/sdc85 |^/dev/block/by-name/userdata ' /proc/mounts || return 1
    persistent_identity=$($BB blkid /dev/sdc85) || return 1
    case "$persistent_identity" in
        *'LABEL="LYNXROOT"'*'UUID="13dc3665-b062-405e-b674-ceae8972fc0f"'*'TYPE="ext4"'*) ;;
        *) log 'PERSISTENT_OPENRC_ROOT_ID_REFUSED'; return 1 ;;
    esac
    persistent_root=/run/lynx/persistent-alpine
    [ ! -e "$persistent_root" ] || return 1
    $BB mkdir -m 700 "$persistent_root" || return 1
    $BB mount -t ext4 -o rw /dev/sdc85 "$persistent_root" || return 1
    persistent_valid=1
    [ -s "$persistent_root/etc/alpine-release" ] || persistent_valid=0
    [ -f "$persistent_root/sbin/openrc-init" ] && [ -x "$persistent_root/sbin/openrc-init" ] || persistent_valid=0
    [ -f "$persistent_root/sbin/openrc" ] && [ -x "$persistent_root/sbin/openrc" ] || persistent_valid=0
    [ -f "$persistent_root/lib/ld-musl-aarch64.so.1" ] && [ -x "$persistent_root/lib/ld-musl-aarch64.so.1" ] || persistent_valid=0
    [ -f "$persistent_root/etc/init.d/lynx-health" ] && [ -x "$persistent_root/etc/init.d/lynx-health" ] || persistent_valid=0
    $BB sh -n "$persistent_root/etc/init.d/lynx-health" >/dev/null 2>&1 || persistent_valid=0
    [ "$(readlink "$persistent_root/etc/runlevels/default/lynx-health")" = ../../init.d/lynx-health ] || persistent_valid=0
    for persistent_point in dev proc sys run; do
        [ -d "$persistent_root/$persistent_point" ] || persistent_valid=0
    done
    if [ "$persistent_valid" != 1 ]; then
        log 'PERSISTENT_OPENRC_ROOT_FUNCTIONAL_REFUSED'
        $BB umount "$persistent_root"
        return 1
    fi
    persistent_mounted=''
    for persistent_point in proc sys dev run; do
        if ! $BB mount -o bind "/$persistent_point" "$persistent_root/$persistent_point"; then
            log "PERSISTENT_OPENRC_BIND_FAILED point=$persistent_point"
            for persistent_undo in run dev sys proc; do
                case " $persistent_mounted " in *" $persistent_undo "*) $BB umount "$persistent_root/$persistent_undo" || true;; esac
            done
            $BB umount "$persistent_root" || true
            return 1
        fi
        persistent_mounted="$persistent_mounted $persistent_point"
    done
    if ! $BB chroot "$persistent_root" /usr/bin/python3 --version >/dev/null 2>&1; then
        log 'PERSISTENT_OPENRC_CHROOT_PROBE_FAILED'
        for persistent_undo in run dev sys proc; do
            $BB umount "$persistent_root/$persistent_undo" || true
        done
        $BB umount "$persistent_root" || true
        return 1
    fi
    if ! $BB chroot "$persistent_root" /sbin/openrc --version >/dev/null 2>&1; then
        log 'PERSISTENT_OPENRC_OPENRC_PROBE_FAILED'
        for persistent_undo in run dev sys proc; do
            $BB umount "$persistent_root/$persistent_undo" || true
        done
        $BB umount "$persistent_root" || true
        return 1
    fi
    $BB sh /run/lynx/lynx-health-supervisor.sh --once || {
        log 'PERSISTENT_OPENRC_FINAL_HEALTH_REFUSED'
        for persistent_undo in run dev sys proc; do
            $BB umount "$persistent_root/$persistent_undo" || true
        done
        $BB umount "$persistent_root" || true
        return 1
    }
    log 'PERSISTENT_OPENRC_PID1_HANDOFF_BEGIN; BUSYBOX_WORKERS_RETAINED'
    exec $BB chroot "$persistent_root" /sbin/openrc-init
}
