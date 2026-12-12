set -eu
# keys arrive on stdin as K4064=... and K1F6C=... (Lynx has no /dev/stdin)
while IFS== read -r k v; do case "$k" in K4064|K1F6C) eval "$k=\$v";; esac; done
[ ${#K4064} = 64 ] && [ ${#K1F6C} = 64 ] || { echo "keys missing"; exit 5; }
C=/etc/lynx/wpa_supplicant.conf
W="wpa_cli -s /run/lynx -p /run/wpa_supplicant -i wlan0"
grep -q 'ssid="MTEL-4064"' $C && { echo "already has MTEL-4064 block; stopping"; exit 3; }
cp -p $C $C.bak-gwyn-20261212
umask 077
awk 'BEGIN{n=0} /^network=\{/{n++} {print} /ssid=4e6f6f626961/ && n==1 {print " priority=2"}' $C > $C.new
cat >> $C.new <<B
network={
 ssid="MTEL-4064"
 psk=$K4064
 key_mgmt=WPA-PSK
 proto=RSN
 priority=3
}
network={
 ssid="M-Tel_1F6C"
 psk=$K1F6C
 key_mgmt=WPA-PSK
 proto=RSN
 priority=1
}
B
chmod 600 $C.new; mv $C.new $C
$W set_network 0 priority 2 >/dev/null
for spec in "MTEL-4064 $K4064 3" "M-Tel_1F6C $K1F6C 1"; do set -- $spec
  id=$($W add_network | tail -1 | awk '{print $NF}')
  case "$id" in *[!0-9]*|"") echo "add_network gave no id: $id"; exit 4;; esac
  $W set_network $id ssid "\"$1\"" >/dev/null; $W set_network $id psk $2 >/dev/null
  $W set_network $id key_mgmt WPA-PSK >/dev/null; $W set_network $id proto RSN >/dev/null
  $W set_network $id priority $3 >/dev/null; $W enable_network $id >/dev/null
done
$W list_networks; $W status | grep -E '^(ssid|wpa_state)='
sed -E 's/(psk=).*/\1<hidden>/' $C; ls -l $C
