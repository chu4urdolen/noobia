#!/bin/sh
# Lynx hardware Volume Down button (Item 13): mtk-kpd.ko ONLY.
# mtk-pmic-keys.ko (Power / Volume Up) is intentionally withheld because its probe
# overwrites MT6363 PMIC long-press reset registers (Gwyn #1073).
set -eu

DISABLE_FLAG=${LYNX_KEYS_DISABLE:-/etc/lynx/keys.disable}
STATE_FILE=${LYNX_KEYS_STATE:-/run/lynx/keys.state}
MOD_DIR=${LYNX_KEYS_MOD_DIR:-/lib/modules/$(uname -r)}
PROC_MODULES=${LYNX_PROC_MODULES:-/proc/modules}
PROC_INPUT=${LYNX_PROC_INPUT:-/proc/bus/input/devices}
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

do_start() {
    if [ -e "$DISABLE_FLAG" ]; then
        write_state "status=disabled flag=$DISABLE_FLAG"
        log "disabled by $DISABLE_FLAG; skipping mtk-kpd"
        return 0
    fi

    if ! grep -q '^oplus_project ' "$PROC_MODULES" 2>/dev/null; then
        write_state "status=skipped reason=missing_dep_oplus_project"
        log "prerequisite module oplus_project not loaded; skipping mtk-kpd"
        return 0
    fi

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

    if ! grep -q '^mtk_kpd ' "$PROC_MODULES" 2>/dev/null; then
        write_state "status=failed reason=mtk_kpd_absent_after_insmod"
        log "mtk_kpd absent after insmod"
        return 1
    fi

    kpd_dev=absent
    grep -qi 'mtk-kpd' "$PROC_INPUT" 2>/dev/null && kpd_dev=present || true
    write_state "status=ready kpd=loaded input_kpd=$kpd_dev"
    log "ready: kpd=loaded input_kpd=$kpd_dev"
}

do_status() {
    kpd=absent
    grep -q '^mtk_kpd ' "$PROC_MODULES" 2>/dev/null && kpd=loaded || true
    disabled=no
    [ -e "$DISABLE_FLAG" ] && disabled=yes || true
    printf 'disabled=%s mtk_kpd=%s\n' "$disabled" "$kpd"
}

case "${1:-}" in
    --start)  do_start ;;
    --status) do_status ;;
    *)
        printf 'Usage: %s --start|--status\n' "$0" >&2
        exit 2
        ;;
esac
