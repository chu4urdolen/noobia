#!/bin/sh
# Lynx NFC bring-up (Item 17: oplus_nfc.ko + nfc_i2c.ko for NXP SN110T).
# Pure I2C + GPIO/EINT; zero PMIC/restart symbols. Never calls rmmod or reboot.
set -eu

MOD_DIR="${LYNX_NFC_MOD_DIR:-/lib/modules/$(uname -r)}"
PROC_MODULES="${LYNX_NFC_PROC_MODULES:-/proc/modules}"
DISABLE_FILE="${LYNX_NFC_DISABLE_FILE:-/etc/lynx/nfc.disable}"
STATE_FILE="${LYNX_NFC_STATE_FILE:-/run/lynx/nfc.state}"
DEV_NODE="${LYNX_NFC_DEV_NODE:-/dev/nq-nci}"
CHIPSET_PROC="${LYNX_NFC_CHIPSET_PROC:-/proc/oplus_nfc/chipset}"
INSMOD_BIN="${LYNX_NFC_INSMOD:-/sbin/insmod}"

log() { printf 'lynx-nfc: %s\n' "$*"; }

write_state() {
    mkdir -p "$(dirname "$STATE_FILE")" 2>/dev/null || true
    printf '%s\n' "$*" > "$STATE_FILE" 2>/dev/null || true
}

mod_loaded() {
    [ -r "$PROC_MODULES" ] && grep -q "^$1 " "$PROC_MODULES"
}

cmd_status() {
    dis=no; [ -e "$DISABLE_FILE" ] && dis=yes
    on=unloaded; mod_loaded oplus_nfc && on=loaded
    ni=unloaded; mod_loaded nfc_i2c && ni=loaded
    dn=absent; [ -e "$DEV_NODE" ] && dn=present
    chip=unknown
    if [ -r "$CHIPSET_PROC" ]; then
        chip="$(tr -d '\r\n\0' < "$CHIPSET_PROC" 2>/dev/null || echo unknown)"
    fi
    printf 'disabled=%s oplus_nfc=%s nfc_i2c=%s dev=%s chipset=%s\n' "$dis" "$on" "$ni" "$dn" "$chip"
}

cmd_start() {
    if [ -e "$DISABLE_FILE" ]; then
        log "disabled via $DISABLE_FILE; skipping"
        write_state "status=disabled"
        return 0
    fi

    for req in oplus_project i2c_mt65xx; do
        if ! mod_loaded "$req"; then
            log "prerequisite $req not loaded; skipping"
            write_state "status=skipped reason=missing_${req}"
            return 0
        fi
    done

    for mod_spec in "oplus_nfc:oplus_nfc.ko" "nfc_i2c:nfc_i2c.ko"; do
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
    log "ready: oplus_nfc=loaded nfc_i2c=loaded dev=$dn"
    write_state "status=ready oplus_nfc=loaded nfc_i2c=loaded dev=$dn"
    return 0
}

case "${1:---start}" in
    --start)  cmd_start ;;
    --status) cmd_status ;;
    *)
        printf 'Usage: %s [--start|--status]\n' "$0" >&2
        exit 2
        ;;
esac
