#!/bin/sh
# Lynx fingerprint sensor bring-up (spec item 18): oplus_fp_common.ko + uff_fp_driver.ko,
# the stock Oplus driver for the optical under-display sensor on spi7.0 (oplus,fp_spi).
# Manual only: never started at boot. Never calls rmmod, reboot or poweroff.
# Biometric matching is NOT possible here (it lives in a TEE trustlet we do not run);
# this proves the driver binds, the sensor powers, and what /dev and input nodes appear.
set -eu

MOD_DIR="${LYNX_FP_MOD_DIR:-/lib/modules/$(uname -r)}"
PROC_MODULES="${LYNX_FP_PROC_MODULES:-/proc/modules}"
DISABLE_FILE="${LYNX_FP_DISABLE_FILE:-/etc/lynx/fp.disable}"
STATE_FILE="${LYNX_FP_STATE_FILE:-/run/lynx/fp.state}"
DEV_NODE="${LYNX_FP_DEV_NODE:-/dev/fingerprint_dev}"
SPI_DEV="${LYNX_FP_SPI_DEV:-/sys/bus/spi/devices/spi7.0}"
INSMOD_BIN="${LYNX_FP_INSMOD:-/sbin/insmod}"
# Stock modules.load order: oplus_bsp_tp_notify (225) -> oplus_fp_common (226) -> uff_fp_driver (244).
PREREQS="olc oplus_bsp_tp_notify mtk_disp_notify spi_mt65xx mcDrvModule"

log() { printf 'lynx-fp: %s\n' "$*"; }

write_state() {
    mkdir -p "$(dirname "$STATE_FILE")" 2>/dev/null || true
    printf '%s\n' "$*" > "$STATE_FILE" 2>/dev/null || true
}

mod_loaded() {
    [ -r "$PROC_MODULES" ] && grep -q "^$1 " "$PROC_MODULES"
}

bound() {
    if [ -e "$SPI_DEV/driver" ]; then
        basename "$(readlink "$SPI_DEV/driver" 2>/dev/null || echo unknown)"
    else
        echo none
    fi
}

cmd_status() {
    dis=no; [ -e "$DISABLE_FILE" ] && dis=yes
    fc=unloaded; mod_loaded oplus_fp_common && fc=loaded
    uf=unloaded; mod_loaded uff_fp_driver && uf=loaded
    dn=absent; [ -e "$DEV_NODE" ] && dn=present
    spi=absent; [ -e "$SPI_DEV" ] && spi=present
    printf 'disabled=%s oplus_fp_common=%s uff_fp_driver=%s spi7.0=%s driver=%s dev=%s\n' \
        "$dis" "$fc" "$uf" "$spi" "$(bound)" "$dn"
}

cmd_start() {
    if [ -e "$DISABLE_FILE" ]; then
        log "disabled via $DISABLE_FILE; skipping"
        write_state "status=disabled"
        return 0
    fi
    if [ ! -e "$SPI_DEV" ]; then
        log "no $SPI_DEV (device tree node missing); skipping"
        write_state "status=skipped reason=no_spi7.0"
        return 0
    fi
    for req in $PREREQS; do
        if ! mod_loaded "$req"; then
            log "prerequisite $req not loaded; skipping"
            write_state "status=skipped reason=missing_${req}"
            return 0
        fi
    done

    for mod_spec in "oplus_fp_common:oplus_fp_common.ko" "uff_fp_driver:uff_fp_driver.ko"; do
        mname="${mod_spec%%:*}"
        mfile="${MOD_DIR}/${mod_spec#*:}"
        if mod_loaded "$mname"; then
            continue
        fi
        if [ ! -f "$mfile" ]; then
            log "module missing: $mfile"
            write_state "status=failed reason=missing_${mname}"
            return 1
        fi
        if ! "$INSMOD_BIN" "$mfile"; then
            log "insmod failed: $mfile"
            write_state "status=failed reason=insmod_${mname}"
            return 1
        fi
    done

    dn=absent; [ -e "$DEV_NODE" ] && dn=present
    drv="$(bound)"
    log "loaded: driver=$drv dev=$dn"
    write_state "status=loaded driver=$drv dev=$dn"
    return 0
}

case "${1:---status}" in
    --start)  cmd_start ;;
    --status) cmd_status ;;
    *)
        printf 'Usage: %s [--start|--status]\n' "$0" >&2
        exit 2
        ;;
esac
