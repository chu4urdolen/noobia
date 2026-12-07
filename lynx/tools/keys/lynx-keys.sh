#!/bin/sh
# Lynx hardware buttons (Item 13): mtk-kpd.ko (VolDown) -> mtk-pmic-keys.ko (Power, VolUp).
# Safe, reversible, Principle-10 compliant:
# - Never triggers shutdown in Alpine (refuses to load if acpid/elogind is active).
# - Does not alter Power+VolDown hardware fastboot combo.
set -eu

DISABLE_FLAG=${LYNX_KEYS_DISABLE:-/etc/lynx/keys.disable}
STATE_FILE=${LYNX_KEYS_STATE:-/run/lynx/keys.state}
MOD_DIR=${LYNX_KEYS_MOD_DIR:-/lib/modules/$(uname -r)}
PROC_MODULES=${LYNX_PROC_MODULES:-/proc/modules}
PROC_INPUT=${LYNX_PROC_INPUT:-/proc/bus/input/devices}
SYS_ROOT=${LYNX_SYS_ROOT:-/sys}
INSMOD_TIMEOUT_S=${LYNX_INSMOD_TIMEOUT_S:-10}

log() {
    printf 'lynx-keys: %s\n' "$*" >&2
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

shutdown_daemon_running() {
    if command -v pgrep >/dev/null 2>&1; then
        pgrep -x acpid >/dev/null 2>&1 && return 0
        pgrep -x elogind >/dev/null 2>&1 && return 0
        pgrep -x systemd-logind >/dev/null 2>&1 && return 0
    fi
    return 1
}

do_start() {
    if [ -e "$DISABLE_FLAG" ]; then
        write_state "status=disabled flag=$DISABLE_FLAG"
        log "disabled by $DISABLE_FLAG; skipping key drivers"
        return 0
    fi

    # Safety gate: never expose KEY_POWER if an Alpine daemon would act on it.
    if [ "${LYNX_KEYS_SKIP_DAEMON_CHECK:-0}" != 1 ] && shutdown_daemon_running; then
        write_state "status=refused reason=shutdown_daemon_active"
        log "acpid/elogind active; refusing to load key drivers so buttons cannot trigger shutdown"
        return 1
    fi

    for req in oplus_project mtk_spmi_pmic; do
        if ! grep -q "^${req} " "$PROC_MODULES" 2>/dev/null; then
            write_state "status=skipped reason=missing_dep_${req}"
            log "prerequisite module $req not loaded; skipping key drivers"
            return 0
        fi
    done

    # Step 1: load mtk-kpd.ko (handles odm:kpd_volume_down + dependency of mtk-pmic-keys).
    if ! grep -q '^mtk_kpd ' "$PROC_MODULES" 2>/dev/null; then
        if [ ! -r "$MOD_DIR/mtk-kpd.ko" ]; then
            write_state "status=skipped reason=mtk_kpd_missing"
            log "missing $MOD_DIR/mtk-kpd.ko"
            return 0
        fi
        bounded_insmod "$MOD_DIR/mtk-kpd.ko" || {
            write_state "status=failed reason=mtk_kpd_insmod_failed"
            log "mtk-kpd.ko insmod failed"
            return 1
        }
    fi

    # Gate: confirm mtk_kpd is present before loading mtk-pmic-keys.
    if ! grep -q '^mtk_kpd ' "$PROC_MODULES" 2>/dev/null; then
        write_state "status=withheld reason=mtk_kpd_absent"
        log "mtk_kpd absent after insmod; withholding mtk-pmic-keys"
        return 1
    fi

    # Step 2: load mtk-pmic-keys.ko (handles MT6363 power + vol-up keys).
    if ! grep -q '^mtk_pmic_keys ' "$PROC_MODULES" 2>/dev/null; then
        if [ ! -r "$MOD_DIR/mtk-pmic-keys.ko" ]; then
            write_state "status=partial kpd=loaded pmic_keys=missing"
            log "missing $MOD_DIR/mtk-pmic-keys.ko"
            return 0
        fi
        bounded_insmod "$MOD_DIR/mtk-pmic-keys.ko" || {
            write_state "status=failed reason=mtk_pmic_keys_insmod_failed kpd=loaded"
            log "mtk-pmic-keys.ko insmod failed"
            return 1
        }
    fi

    kpd_dev=absent
    pmic_dev=absent
    grep -qi 'mtk-kpd' "$PROC_INPUT" 2>/dev/null && kpd_dev=present || true
    grep -qi 'mtk-pmic-keys' "$PROC_INPUT" 2>/dev/null && pmic_dev=present || true
    write_state "status=ready kpd=loaded pmic_keys=loaded input_kpd=$kpd_dev input_pmic=$pmic_dev"
    log "ready: kpd=loaded pmic_keys=loaded input_kpd=$kpd_dev input_pmic=$pmic_dev"
}

do_status() {
    kpd=absent
    pmic=absent
    grep -q '^mtk_kpd ' "$PROC_MODULES" 2>/dev/null && kpd=loaded || true
    grep -q '^mtk_pmic_keys ' "$PROC_MODULES" 2>/dev/null && pmic=loaded || true
    disabled=no
    [ -e "$DISABLE_FLAG" ] && disabled=yes || true
    printf 'disabled=%s mtk_kpd=%s mtk_pmic_keys=%s\n' "$disabled" "$kpd" "$pmic"
}

case "${1:-}" in
    --start)  do_start ;;
    --status) do_status ;;
    *)
        printf 'Usage: %s --start|--status\n' "$0" >&2
        exit 2
        ;;
esac
