#!/bin/sh
# Lynx wired USB rescue path (Item 10): xhci-mtk-hcd -> gate -> mtu3 -> CDC NCM gadget.
# Safe, reversible, Principle-10 compliant (never powers off or reboots; never force-rmmods mtu3).
set -eu

DISABLE_FLAG=${LYNX_USB_RESCUE_DISABLE:-/etc/lynx/usb-rescue.disable}
STATE_FILE=${LYNX_USB_RESCUE_STATE:-/run/lynx/usb-rescue.state}
PID_FILE=${LYNX_USB_RESCUE_PID:-/run/lynx/usb-rescue-dropbear.pid}
MOD_DIR=${LYNX_USB_MOD_DIR:-/lib/modules/$(uname -r)}
PROC_MODULES=${LYNX_PROC_MODULES:-/proc/modules}
SYS_ROOT=${LYNX_SYS_ROOT:-/sys}
CONFIGFS_ROOT=${LYNX_CONFIGFS_ROOT:-/sys/kernel/config/usb_gadget}
GADGET_NAME=${LYNX_USB_GADGET_NAME:-lynx_rescue}
USB_IFACE=${LYNX_USB_IFACE:-usb0}
USB_IP=${LYNX_USB_IP:-10.77.0.2/30}
USB_IP_ONLY=${USB_IP%%/*}
USB_SSH_PORT=${LYNX_USB_SSH_PORT:-2222}
DROPBEAR_BIN=${LYNX_DROPBEAR_BIN:-/usr/sbin/dropbear}
HOST_KEY=${LYNX_USB_HOST_KEY:-/etc/dropbear/dropbear_ed25519_host_key}
FALLBACK_HOST_KEY=${LYNX_USB_FALLBACK_HOST_KEY:-/etc/dropbear/lynx_ed25519_host_key}
HOST_MAC=${LYNX_USB_HOST_MAC:-02:6e:6f:6f:62:01}
DEV_MAC=${LYNX_USB_DEV_MAC:-02:6e:6f:6f:62:02}
INSMOD_TIMEOUT_S=${LYNX_INSMOD_TIMEOUT_S:-10}

GADGET_DIR="$CONFIGFS_ROOT/$GADGET_NAME"
USB0_DEV="$SYS_ROOT/devices/platform/soc/11201000.usb0"
PHY0_DRV="$SYS_ROOT/devices/platform/soc/11e43000.usb-phy0/driver"
UDC_CLASS="$SYS_ROOT/class/udc"

log() {
    printf 'lynx-usb-rescue: %s\n' "$*" >&2
}

write_state() {
    mkdir -p "$(dirname "$STATE_FILE")"
    printf '%s\n' "$*" > "${STATE_FILE}.tmp"
    mv "${STATE_FILE}.tmp" "$STATE_FILE"
}

find_real_udc() {
    for entry in "$UDC_CLASS"/*; do
        [ -e "$entry" ] || continue
        name=$(basename "$entry")
        case "$name" in
            dummy_udc*) continue ;;
            *) printf '%s\n' "$name"; return 0 ;;
        esac
    done
    return 1
}

bounded_insmod() {
    mod_path=$1
    if command -v timeout >/dev/null 2>&1; then
        timeout -k 2 "$INSMOD_TIMEOUT_S" insmod "$mod_path"
    else
        insmod "$mod_path"
    fi
}

do_stop() {
    if [ -r "$PID_FILE" ]; then
        pid=$(cat "$PID_FILE" 2>/dev/null || true)
        case "$pid" in
            ''|*[!0-9]*) ;;
            *) kill "$pid" 2>/dev/null || true ;;
        esac
        rm -f "$PID_FILE"
    fi
    if [ -d "$SYS_ROOT/class/net/$USB_IFACE" ]; then
        ip link set "$USB_IFACE" down 2>/dev/null || true
    fi
    if [ -f "$GADGET_DIR/UDC" ]; then
        printf '\n' > "$GADGET_DIR/UDC" 2>/dev/null || true
    fi
    if [ -d "$GADGET_DIR" ]; then
        rm -f "$GADGET_DIR/configs/c.1/ncm.usb0" 2>/dev/null || true
        rmdir "$GADGET_DIR/configs/c.1/strings/0x409" 2>/dev/null || true
        rmdir "$GADGET_DIR/configs/c.1" 2>/dev/null || true
        rmdir "$GADGET_DIR/functions/ncm.usb0" 2>/dev/null || true
        rmdir "$GADGET_DIR/strings/0x409" 2>/dev/null || true
        rmdir "$GADGET_DIR" 2>/dev/null || true
    fi
    write_state "status=stopped udc=unbound"
    log "stopped cleanly (gadget unbound; kernel modules left loaded safely)"
}

do_status() {
    xhci=absent
    mtu3=absent
    grep -q '^xhci_mtk_hcd ' "$PROC_MODULES" 2>/dev/null && xhci=present || true
    grep -q '^mtu3 ' "$PROC_MODULES" 2>/dev/null && mtu3=loaded || true
    udc=$(find_real_udc 2>/dev/null || echo absent)
    bound=$(cat "$GADGET_DIR/UDC" 2>/dev/null || echo "")
    [ -n "$bound" ] || bound=unbound
    disabled=no
    [ -e "$DISABLE_FLAG" ] && disabled=yes || true
    printf 'disabled=%s xhci=%s mtu3=%s udc=%s bound=%s\n' \
        "$disabled" "$xhci" "$mtu3" "$udc" "$bound"
}

do_start() {
    if [ -e "$DISABLE_FLAG" ]; then
        write_state "status=disabled flag=$DISABLE_FLAG"
        log "disabled by $DISABLE_FLAG; skipping module load and gadget bind"
        return 0
    fi

    if [ ! -e "$PHY0_DRV" ]; then
        write_state "status=skipped reason=phy0_unbound xhci=absent mtu3=skipped udc=absent"
        log "USB PHY 11e43000.usb-phy0 has no bound driver; withholding USB gadget"
        return 0
    fi

    if [ ! -d "$CONFIGFS_ROOT" ]; then
        write_state "status=skipped reason=configfs_missing xhci=absent mtu3=skipped udc=absent"
        log "configfs usb_gadget not mounted at $CONFIGFS_ROOT; skipping"
        return 0
    fi

    # Step 1: load xhci-mtk-hcd BEFORE mtu3 (guard against stock mtu3 host-init NULL deref).
    if ! grep -q '^xhci_mtk_hcd ' "$PROC_MODULES" 2>/dev/null; then
        if [ ! -r "$MOD_DIR/xhci-mtk-hcd.ko" ]; then
            write_state "status=skipped reason=xhci_module_missing xhci=absent mtu3=skipped udc=absent"
            log "missing $MOD_DIR/xhci-mtk-hcd.ko; withholding mtu3"
            return 0
        fi
        bounded_insmod "$MOD_DIR/xhci-mtk-hcd.ko" || true
    fi

    # Step 2: presence gate — NEVER load mtu3 if xhci_mtk_hcd is absent.
    xhci_ok=0
    for _ in 1 2 3 4 5; do
        if grep -q '^xhci_mtk_hcd ' "$PROC_MODULES" 2>/dev/null; then
            xhci_ok=1
            break
        fi
        sleep 1
    done
    if [ "$xhci_ok" != 1 ]; then
        write_state "status=withheld reason=xhci_absent xhci=absent mtu3=skipped udc=absent"
        log "xhci_mtk_hcd absent after gate; withholding mtu3"
        return 0
    fi

    # Step 3: load mtu3 (never load extcon-mtk-usb — keeps mt6375 charging untouched).
    if ! grep -q '^mtu3 ' "$PROC_MODULES" 2>/dev/null; then
        if [ ! -r "$MOD_DIR/mtu3.ko" ]; then
            write_state "status=skipped reason=mtu3_module_missing xhci=present mtu3=skipped udc=absent"
            log "missing $MOD_DIR/mtu3.ko"
            return 0
        fi
        bounded_insmod "$MOD_DIR/mtu3.ko" || {
            write_state "status=failed reason=mtu3_insmod_failed xhci=present mtu3=failed udc=absent"
            log "mtu3.ko insmod failed"
            return 0
        }
    fi

    # Step 4: wait for a real (non-dummy) UDC.
    udc=''
    for _ in 1 2 3 4 5; do
        udc=$(find_real_udc 2>/dev/null || true)
        [ -n "$udc" ] && break
        sleep 1
    done
    if [ -z "$udc" ]; then
        write_state "status=no_udc xhci=present mtu3=loaded udc=absent"
        log "no real UDC appeared after mtu3 load"
        return 0
    fi

    # Force peripheral/device role if the sysfs mode switch is exposed (never source VBUS host power).
    if [ -w "$USB0_DEV/mode" ]; then
        printf 'device\n' > "$USB0_DEV/mode" 2>/dev/null || true
    fi

    # Step 5: compose CDC NCM gadget (built-in CONFIG_USB_CONFIGFS_NCM=y, zero extra .ko).
    mkdir -p "$GADGET_DIR/strings/0x409" "$GADGET_DIR/configs/c.1/strings/0x409" "$GADGET_DIR/functions/ncm.usb0"
    printf '0x1d6b\n' > "$GADGET_DIR/idVendor"
    printf '0x0104\n' > "$GADGET_DIR/idProduct"
    printf '0x0100\n' > "$GADGET_DIR/bcdDevice"
    printf '0x0200\n' > "$GADGET_DIR/bcdUSB"
    printf 'Noobia\n' > "$GADGET_DIR/strings/0x409/manufacturer"
    printf 'Lynx USB Rescue\n' > "$GADGET_DIR/strings/0x409/product"
    printf 'lynx-usb-rescue\n' > "$GADGET_DIR/strings/0x409/serialnumber"
    printf 'CDC NCM Rescue\n' > "$GADGET_DIR/configs/c.1/strings/0x409/configuration"
    printf '500\n' > "$GADGET_DIR/configs/c.1/MaxPower"
    printf '%s\n' "$HOST_MAC" > "$GADGET_DIR/functions/ncm.usb0/host_addr"
    printf '%s\n' "$DEV_MAC" > "$GADGET_DIR/functions/ncm.usb0/dev_addr"
    if [ ! -L "$GADGET_DIR/configs/c.1/ncm.usb0" ]; then
        ln -s "$GADGET_DIR/functions/ncm.usb0" "$GADGET_DIR/configs/c.1/ncm.usb0"
    fi

    # Step 6: bind UDC and verify by read-back (always write state even under set -e).
    if ! printf '%s\n' "$udc" > "$GADGET_DIR/UDC" 2>/dev/null; then
        write_state "status=bind_failed reason=udc_write_error xhci=present mtu3=loaded udc=$udc"
        log "failed to write $udc to $GADGET_DIR/UDC"
        return 1
    fi
    bound=$(cat "$GADGET_DIR/UDC" 2>/dev/null || true)
    if [ "$bound" != "$udc" ]; then
        write_state "status=bind_failed xhci=present mtu3=loaded udc=$udc bound=${bound:-empty}"
        log "UDC read-back mismatch: expected $udc, got ${bound:-empty}"
        return 1
    fi

    # Step 7: configure point-to-point IPv4 on usb0 (NO default route!).
    for _ in 1 2 3 4 5; do
        [ -d "$SYS_ROOT/class/net/$USB_IFACE" ] && break
        sleep 1
    done
    if [ -d "$SYS_ROOT/class/net/$USB_IFACE" ]; then
        if ! ip addr replace "$USB_IP" dev "$USB_IFACE"; then
            write_state "status=ip_failed reason=addr_replace xhci=present mtu3=loaded udc=$udc bound=$bound iface=$USB_IFACE"
            log "ip addr replace $USB_IP dev $USB_IFACE failed"
            return 1
        fi
        if ! ip link set "$USB_IFACE" up; then
            write_state "status=ip_failed reason=link_up xhci=present mtu3=loaded udc=$udc bound=$bound iface=$USB_IFACE"
            log "ip link set $USB_IFACE up failed"
            return 1
        fi
    else
        write_state "status=no_iface xhci=present mtu3=loaded udc=$udc bound=$bound iface=missing"
        log "interface $USB_IFACE did not appear after UDC bind"
        return 1
    fi

    # Step 8: start dedicated key-only Dropbear bound ONLY to USB_IP_ONLY:USB_SSH_PORT.
    key="$HOST_KEY"
    [ -r "$key" ] || key="$FALLBACK_HOST_KEY"
    if [ -x "$DROPBEAR_BIN" ] && [ -r "$key" ]; then
        if [ -r "$PID_FILE" ] && kill -0 "$(cat "$PID_FILE" 2>/dev/null)" 2>/dev/null; then
            :
        else
            "$DROPBEAR_BIN" -s -j -k -p "${USB_IP_ONLY}:${USB_SSH_PORT}" -r "$key" -P "$PID_FILE"
        fi
    fi

    write_state "status=ready xhci=present mtu3=loaded udc=$udc bound=$bound iface=$USB_IFACE ip=$USB_IP"
    log "ready: udc=$udc iface=$USB_IFACE ip=$USB_IP"
}

case "${1:-}" in
    --start)  do_start ;;
    --stop)   do_stop ;;
    --status) do_status ;;
    *)
        printf 'Usage: %s --start|--stop|--status\n' "$0" >&2
        exit 2
        ;;
esac
