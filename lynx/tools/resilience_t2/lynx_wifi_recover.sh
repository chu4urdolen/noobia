#!/bin/sh
# lynx_wifi_recover.sh — T2 Wi-Fi / DHCP Link Recovery Guard for Lynx.
#
# In Alpine, lynx-wifi runs udhcpc one-shot (-n -q) at boot. If the AP restarts,
# Wi-Fi drops and re-associates, or the DHCP lease expires, wlan0 can end up with
# carrier=1 but no IPv4 address (or wpa_supplicant dead).
#
# It can also look connected while no data passes (2026-12-07, 72 minutes dark after
# the access point changed channel). So the link only counts as healthy when the
# router or Nexus answers a ping. When neither does, ask wpa_supplicant to
# associate again, with a growing pause between tries.
#
# Safety invariants:
# - NEVER touches wlan0 when carrier=1, IPv4 is present, and the router or Nexus answers.
# - A missing ping command counts as an answer, so it never resets the link. (BusyBox ping
#   exits 1 both for silence and for its own errors, so those two look the same.)
# - NEVER kills an existing wpa_supplicant (protects rescue SSH).
# - NEVER calls reboot, poweroff, halt, or shutdown (Principle 10).
# - Disable switch: /etc/lynx/wifi-recover.disable
set -u

IFACE=${LYNX_WIFI_IFACE:-wlan0}
SYS_NET=${LYNX_SYS_NET:-/sys/class/net}
WPA_CONF=${LYNX_WPA_CONF:-/etc/lynx/wpa_supplicant.conf}
DISABLE_FILE=${LYNX_WIFI_RECOVER_DISABLE:-/etc/lynx/wifi-recover.disable}
IP_CMD=${LYNX_IP_CMD:-/sbin/ip}
UDHCPC_CMD=${LYNX_UDHCPC_CMD:-/sbin/udhcpc}
WPA_CMD=${LYNX_WPA_CMD:-/sbin/wpa_supplicant}
WPA_CLI=${LYNX_WPA_CLI:-/sbin/wpa_cli}
PING_CMD=${LYNX_PING_CMD:-/bin/ping}
TARGETS=${LYNX_WIFI_TARGETS:-"192.168.100.1 192.168.100.106"}
SUBNET_REGEX=${LYNX_WIFI_SUBNET_REGEX:-'inet 192\.168\.100\.[0-9]+/24 '}
INTERVAL=${LYNX_WIFI_RECOVER_INTERVAL:-15}
FAILS_TO_ACT=${LYNX_WIFI_FAILS_TO_ACT:-3}
COOLDOWN_S=${LYNX_WIFI_COOLDOWN_S:-45}
LINK_COOLDOWN_S=${LYNX_WIFI_LINK_COOLDOWN_S:-60}
LINK_COOLDOWN_MAX_S=${LYNX_WIFI_LINK_COOLDOWN_MAX_S:-900}

log() {
    echo "LYNX_WIFI_RECOVER $*"
    if command -v logger >/dev/null 2>&1; then
        logger -t lynx-wifi-recover "$*" 2>/dev/null || true
    fi
}

has_carrier() {
    [ "$(cat "$SYS_NET/$IFACE/carrier" 2>/dev/null)" = "1" ]
}

has_ipv4() {
    "$IP_CMD" -4 addr show dev "$IFACE" 2>/dev/null | grep -Eq "$SUBNET_REGEX"
}

# True when any target answers. Exit codes: 0 answer, 1 silence, other = ping could not start.
passes_data() {
    for target in $TARGETS; do
        "$PING_CMD" -c 2 -W 2 -I "$IFACE" "$target" >/dev/null 2>&1
        [ $? -eq 1 ] || return 0
    done
    return 1
}

healthy() {
    has_carrier && has_ipv4 && passes_data
}

wpa_alive() {
    if [ -n "${LYNX_WPA_ALIVE_OVERRIDE:-}" ]; then
        [ "$LYNX_WPA_ALIVE_OVERRIDE" = "1" ]
        return $?
    fi
    for proc in /proc/[0-9]*; do
        [ -r "$proc/comm" ] || continue
        [ "$(cat "$proc/comm" 2>/dev/null)" = "wpa_supplicant" ] || continue
        return 0
    done
    return 1
}

recover_once() {
    if [ -e "$DISABLE_FILE" ]; then
        echo "LYNX_WIFI_RECOVER disabled"
        return 0
    fi
    if healthy; then
        echo "LYNX_WIFI_RECOVER ok"
        return 0
    fi
    if ! wpa_alive && [ -s "$WPA_CONF" ]; then
        log "wpa_supplicant absent; starting on $IFACE"
        "$IP_CMD" link set "$IFACE" up 2>/dev/null || true
        "$WPA_CMD" -B -D nl80211 -i "$IFACE" -c "$WPA_CONF" \
            -P /run/lynx/alpine-wpa.pid -f /run/lynx/alpine-wpa.log 2>/dev/null || {
            log "WARN: wpa_supplicant start failed"
            return 1
        }
        return 0
    fi
    if has_carrier && ! has_ipv4; then
        log "carrier=1 but IPv4 missing on $IFACE; renewing DHCP"
        "$UDHCPC_CMD" -n -q -t 6 -T 4 -i "$IFACE" -x hostname:lynx >/dev/null 2>&1 || {
            log "WARN: udhcpc failed on $IFACE"
            return 1
        }
        if has_ipv4; then
            log "RECOVERED: IPv4 restored on $IFACE"
            return 0
        fi
        return 1
    fi
    if has_carrier; then
        log "connected but no answer from $TARGETS; associating again"
        # -s: wpa_supplicant still runs in the boot image's root, where Alpine's /tmp does not exist;
        # without a reply socket under the shared /run, wpa_cli only times out (checked 2026-12-08).
        if "$WPA_CLI" -s /run/lynx -p /run/wpa_supplicant -i "$IFACE" reassociate 2>/dev/null | grep -q '^OK'; then
            log "association requested"
        else
            log "WARN: reassociate was not confirmed"
        fi
        return 1
    fi
    log "waiting: carrier=0 on $IFACE (wpa_supplicant active)"
    return 1
}

case "${1:-}" in
    --once)
        recover_once
        exit $?
        ;;
    --watch)
        misses=0
        link_pause=$LINK_COOLDOWN_S
        while :; do
            if [ -e "$DISABLE_FILE" ] || healthy; then
                misses=0
                link_pause=$LINK_COOLDOWN_S
            else
                misses=$((misses + 1))
                if [ "$misses" -ge "$FAILS_TO_ACT" ]; then
                    pause=$COOLDOWN_S
                    if has_carrier && has_ipv4; then
                        pause=$link_pause
                        link_pause=$((link_pause * 2))
                        [ "$link_pause" -le "$LINK_COOLDOWN_MAX_S" ] || link_pause=$LINK_COOLDOWN_MAX_S
                    fi
                    recover_once || true
                    misses=0
                    sleep "$pause"
                    continue
                fi
            fi
            sleep "$INTERVAL"
        done
        ;;
    *)
        echo "usage: lynx_wifi_recover.sh --once|--watch" >&2
        exit 2
        ;;
esac
