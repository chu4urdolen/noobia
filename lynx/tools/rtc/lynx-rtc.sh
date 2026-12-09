#!/bin/sh
# Lynx hardware clock (Item 11): MT6685 Clock IC RTC (rtc-mt6685.ko).
# Safe, reversible, Principle-10 compliant (never sets power-on/KPOC alarms, never jumps clock to 1970).
set -eu

DISABLE_FLAG=${LYNX_RTC_DISABLE:-/etc/lynx/rtc.disable}
STATE_FILE=${LYNX_RTC_STATE:-/run/lynx/rtc.state}
MOD_DIR=${LYNX_RTC_MOD_DIR:-/lib/modules/$(uname -r)}
PROC_MODULES=${LYNX_PROC_MODULES:-/proc/modules}
SYS_ROOT=${LYNX_SYS_ROOT:-/sys}
RTC_DEV=${LYNX_RTC_DEV:-/dev/rtc0}
ATAG_BOOT=${LYNX_ATAG_BOOT:-/proc/device-tree/chosen/atag,boot}
MIN_SANE_EPOCH=${LYNX_RTC_MIN_EPOCH:-1767225600}  # 2026-01-01T00:00:00Z
INSMOD_TIMEOUT_S=${LYNX_INSMOD_TIMEOUT_S:-10}

RTC_PLAT_DEV="$SYS_ROOT/bus/platform/devices/mt6685-rtc"
RTC_EPOCH_SYS="$SYS_ROOT/class/rtc/rtc0/since_epoch"

log() {
    printf 'lynx-rtc: %s\n' "$*" >&2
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

epoch_now() {
    now=$(date +%s 2>/dev/null || echo 0)
    case "$now" in ''|*[!0-9]*) now=0 ;; esac
    printf '%s\n' "$now"
}

uptime_s() {
    cut -d. -f1 /proc/uptime
}

read_bootmode() {
    # Word at byte offset 8 (32-bit LE uint) of /proc/device-tree/chosen/atag,boot.
    # Modes 8 and 9 are charger/KPOC boot; rtc-mt6685.ko calls kernel_restart if a
    # stored Android power-on alarm is due in those modes (Gwyn #1061).
    if [ ! -r "$ATAG_BOOT" ]; then
        return 1
    fi
    bytes=$(wc -c < "$ATAG_BOOT" 2>/dev/null | tr -d ' \n' || echo 0)
    case "$bytes" in ''|*[!0-9]*) return 1 ;; esac
    [ "$bytes" -ge 12 ] || return 1
    mode=$(od -An -j8 -N4 -tu4 "$ATAG_BOOT" 2>/dev/null | tr -d ' \n' || true)
    case "$mode" in ''|*[!0-9]*) return 1 ;; esac
    printf '%s\n' "$mode"
    return 0
}

do_start() {
    if [ -e "$DISABLE_FLAG" ]; then
        write_state "status=disabled flag=$DISABLE_FLAG"
        log "disabled by $DISABLE_FLAG; skipping rtc-mt6685 load"
        return 0
    fi

    bootmode=$(read_bootmode 2>/dev/null || true)
    if [ -z "$bootmode" ]; then
        write_state "status=skipped reason=bootmode_unreadable"
        log "atag,boot missing or unreadable ($ATAG_BOOT); skipping rtc-mt6685"
        return 0
    fi
    if [ "$bootmode" = 8 ] || [ "$bootmode" = 9 ]; then
        write_state "status=skipped reason=charger_bootmode bootmode=$bootmode"
        log "bootmode=$bootmode (charger/KPOC); skipping rtc-mt6685 to avoid power-on alarm restart"
        return 0
    fi
    log "bootmode=$bootmode ok"

    for req in mt6685_core aee_aed; do
        if ! grep -q "^${req} " "$PROC_MODULES" 2>/dev/null; then
            write_state "status=skipped reason=missing_dep_${req}"
            log "prerequisite module $req not loaded; skipping rtc-mt6685"
            return 0
        fi
    done

    # Without date the kernel's clock jump could not be undone; without hwclock or od
    # the sync and the bootmode guard cannot work. Load nothing then (Dushich #1154).
    for tool in date hwclock od; do
        if ! command -v "$tool" >/dev/null 2>&1; then
            write_state "status=skipped reason=missing_tool_${tool}"
            log "$tool not found; skipping rtc-mt6685"
            return 0
        fi
    done

    if [ ! -e "$RTC_PLAT_DEV" ]; then
        write_state "status=skipped reason=mt6685_rtc_device_absent"
        log "platform device $RTC_PLAT_DEV absent; skipping"
        return 0
    fi

    # The kernel sets the system clock from the chip the moment the driver loads
    # (hctosys; on 2026-12-09 that put Lynx in 2010 for 11 s). Remember the time first.
    before=$(epoch_now)
    up_before=$(uptime_s)

    if ! grep -q '^rtc_mt6685 ' "$PROC_MODULES" 2>/dev/null; then
        if [ ! -r "$MOD_DIR/rtc-mt6685.ko" ]; then
            write_state "status=skipped reason=module_missing"
            log "missing $MOD_DIR/rtc-mt6685.ko"
            return 0
        fi
        bounded_insmod "$MOD_DIR/rtc-mt6685.ko" || {
            write_state "status=failed reason=insmod_failed"
            log "rtc-mt6685.ko insmod failed"
            insmod_failed=1
        }
    fi

    # A clock that was sane before wins over whatever the kernel took from the chip.
    # This runs before anything else, also when insmod failed or timed out.
    restored=no
    if [ "$before" -ge "$MIN_SANE_EPOCH" ]; then
        expected=$((before + $(uptime_s) - up_before))
        off=$(($(epoch_now) - expected))
        if [ "$off" -gt 2 ] || [ "$off" -lt -2 ]; then
            if date -u -s "@$expected" >/dev/null 2>&1; then
                restored=yes
                log "the kernel moved the clock by $off s; put back to $expected"
            else
                restored=failed
                log "the kernel moved the clock by $off s and it could NOT be put back"
            fi
        fi
    fi
    if [ "${insmod_failed:-0}" != 0 ]; then
        write_state "status=failed reason=insmod_failed restored=$restored"
        return 0
    fi
    if [ "$restored" = failed ]; then
        write_state "status=failed reason=clock_not_restored"
        return 0
    fi

    ready=0
    for _ in 1 2 3; do
        if [ -r "$RTC_EPOCH_SYS" ] || [ -c "$RTC_DEV" ]; then
            ready=1
            break
        fi
        sleep 1
    done
    if [ "$ready" != 1 ]; then
        write_state "status=no_rtc0 module=loaded restored=$restored"
        log "rtc0 did not appear after rtc-mt6685 load"
        return 0
    fi

    sys_epoch=$(epoch_now)
    rtc_epoch=$(cat "$RTC_EPOCH_SYS" 2>/dev/null || echo 0)
    case "$rtc_epoch" in ''|*[!0-9]*) rtc_epoch=0 ;; esac
    diff=$((sys_epoch - rtc_epoch))

    synced=none
    if [ "$before" -ge "$MIN_SANE_EPOCH" ]; then
        # The system clock was right already: give the chip the same time if it differs.
        if [ "$diff" -gt 2 ] || [ "$diff" -lt -2 ]; then
            if hwclock -w -u -f "$RTC_DEV" 2>/dev/null; then
                synced=to_rtc_seed
            else
                synced=hwclock_w_failed
            fi
        fi
    elif [ "$rtc_epoch" -ge "$MIN_SANE_EPOCH" ]; then
        # An ordinary start without a clock: the chip's time is the better one. Usually the kernel has set it already.
        if [ "$diff" -le 2 ] && [ "$diff" -ge -2 ] || hwclock -s -u -f "$RTC_DEV" 2>/dev/null; then
            synced=from_rtc
        else
            synced=hwclock_s_failed
        fi
    fi

    write_state "status=ready module=loaded bootmode=$bootmode rtc_epoch=$rtc_epoch sys_epoch=$sys_epoch sync=$synced restored=$restored"
    log "ready: bootmode=$bootmode rtc_epoch=$rtc_epoch sys_epoch=$sys_epoch sync=$synced"
}

do_sync_to_hw() {
    if [ -e "$DISABLE_FLAG" ]; then
        log "disabled by $DISABLE_FLAG; skipping hwclock -w"
        return 0
    fi
    if ! grep -q '^rtc_mt6685 ' "$PROC_MODULES" 2>/dev/null; then
        return 0
    fi
    if [ ! -e "$RTC_DEV" ] && [ ! -r "$RTC_EPOCH_SYS" ]; then
        return 0
    fi
    sys_epoch=$(date +%s 2>/dev/null || echo 0)
    case "$sys_epoch" in ''|*[!0-9]*) sys_epoch=0 ;; esac
    if [ "$sys_epoch" -ge "$MIN_SANE_EPOCH" ]; then
        hwclock -w -u -f "$RTC_DEV" 2>/dev/null || log "hwclock -w failed"
        write_state "status=synced_to_hw sys_epoch=$sys_epoch"
    else
        log "system clock ($sys_epoch) < $MIN_SANE_EPOCH; refusing to write bogus time to RTC"
    fi
}

do_status() {
    mod=absent
    grep -q '^rtc_mt6685 ' "$PROC_MODULES" 2>/dev/null && mod=loaded || true
    rtc_epoch=$(cat "$RTC_EPOCH_SYS" 2>/dev/null || echo absent)
    disabled=no
    [ -e "$DISABLE_FLAG" ] && disabled=yes || true
    printf 'disabled=%s module=%s rtc_epoch=%s\n' "$disabled" "$mod" "$rtc_epoch"
}

case "${1:-}" in
    --start)      do_start ;;
    --sync-to-hw) do_sync_to_hw ;;
    --status)     do_status ;;
    *)
        printf 'Usage: %s --start|--sync-to-hw|--status\n' "$0" >&2
        exit 2
        ;;
esac
