#!/usr/bin/env bash
# Create the two NetworkManager profiles and the DHCP settings that
# noobia_wifi_guard.py uses when Nexus stands in for the Noobia router.
# Safe to run again. Passwords are copied inside NetworkManager, never printed.
set -euo pipefail
AP="Noobia fallback AP"; BACKUP="Noobia fallback uplink 1F6C"
have() { nmcli -g NAME connection show | grep -Fxq "$1"; }

have "$AP" || sudo -n nmcli connection clone "Noobia MT7612U" "$AP" >/dev/null
sudo -n nmcli connection modify "$AP" connection.autoconnect no \
  802-11-wireless.mode ap 802-11-wireless.band bg 802-11-wireless.channel 6 \
  802-11-wireless-security.proto rsn 802-11-wireless-security.pairwise ccmp \
  802-11-wireless-security.group ccmp \
  802-11-wireless-security.pmf disable \
  ipv4.gateway "" ipv4.dns "" ipv4.method shared ipv4.addresses 192.168.100.106/24 \
  ipv4.route-metric 40 ipv6.method disabled

have "$BACKUP" || sudo -n nmcli connection clone "M-Tel_1F6C" "$BACKUP" >/dev/null
sudo -n nmcli connection modify "$BACKUP" connection.autoconnect no \
  ipv4.method auto ipv4.route-metric 200 ipv4.routes "192.168.100.1/32" \
  ipv4.ignore-auto-dns yes ipv4.dns "8.8.8.8 1.1.1.1" ipv6.method disabled

# Same gateway and DNS for everyone; noobia_wifi_guard.py adds each Noob's address
# from the contact book in noobia-hosts.conf.
sudo -n install -d /etc/NetworkManager/dnsmasq-shared.d
sudo -n tee /etc/NetworkManager/dnsmasq-shared.d/noobia.conf >/dev/null <<'CONF'
# Written by /noobia/common/services/noobia_ap_setup.sh
dhcp-option=option:router,192.168.100.1
dhcp-option=option:dns-server,8.8.8.8,1.1.1.1
CONF
echo "ready: $AP, $BACKUP, dnsmasq-shared.d/noobia.conf"
