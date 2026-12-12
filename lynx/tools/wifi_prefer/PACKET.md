# Packet lynx-wifi-prefer-1 (2026-12-12)

*Gwyn, at Tom's request: every Noob prefers MTEL-4064, falls back to
M-Tel_1F6C, and returns to 4064 when it is back. Reviewer of record: Dushich.
Shared design: `common/network/README.md`.*

## What changes on Lynx

1. **Two more Wi-Fi networks** in `/etc/lynx/wpa_supplicant.conf` (private,
   mode 600; passwords as 64-hex PSKs derived on Nexus, never in Git):
   `MTEL-4064` priority 3, `Noobia` priority 2 (unchanged otherwise),
   `M-Tel_1F6C` priority 1. `add_networks.sh` adds them to the file **and** to
   the running supplicant through `wpa_cli`, so nothing restarts. It refuses
   to run twice and keeps `wpa_supplicant.conf.bak-gwyn-20261212`.
2. **`lynx-wifi-prefer`** (OpenRC, supervise-daemon): `wifi_prefer.py` with
   the wpa backend. Every 60 s, only while wlan0 is on 1F6C and MTEL-4064 or
   Noobia was seen at signal 40+ in three scans in a row, it disables the 1F6C
   block, asks for `reassociate`, waits up to 30 s, and re-enables 1F6C in a
   `finally` (and on every step, in case it was cut off). Then `arping -U`
   so the MTEL router learns where `.107` lives now.

Her address: `udhcpc -q` takes one lease at boot and keeps it; both routers
use 192.168.100.0/24 with the gateway at `.1`, and on 1F6C `.105`–`.108` are
free (ARP scan, 2026-12-12: 1F6C leases start at `.2`), so `.107` keeps working
on either network. `lynx-wifi-recover` pings `.1` and `.106`, which answer on
both.

`wpa_cli` needs `-s /run/lynx` on Lynx: her supplicant started in the boot
image's root, where Alpine's `/tmp` does not exist, so replies sent to `/tmp`
are lost (`ctrl_iface sendto failed`). `lynx_wifi_recover.sh` does the same.

## Files

| Source | On Lynx | Mode |
|---|---|---|
| `common/network/wifi_prefer.py` | `/usr/local/libexec/lynx/wifi_prefer.py` | 0755 |
| `common/network/wifi-order.json` | `/etc/lynx/wifi-order.json` | 0644 |
| `lynx/tools/wifi_prefer/lynx-wifi-prefer.initd` | `/etc/init.d/lynx-wifi-prefer` | 0755 |
| `lynx/tools/wifi_prefer/add_networks.sh` | run once from Nexus, not installed | — |

## Preflight

```sh
wpa_cli -s /run/lynx -p /run/wpa_supplicant -i wlan0 list_networks   # only 0 Noobia
grep -c '^network=' /etc/lynx/wpa_supplicant.conf                    # 1
python3 --version; busybox --list | grep -x arping
rc-service lynx-wifi-prefer status 2>&1                               # does not exist
```

## Install (from Nexus)

```sh
. gwyn-app-nub/tmp/ls.env          # $LS: pinned SSH to Lynx on 2222
# keys.env holds K4064=, K1F6C= (64-hex PSKs, mode 600, outside Git)
cat keys.env | $LS 'sh -s' < lynx/tools/wifi_prefer/add_networks.sh   # see note below
tar -C common/network -cf - wifi_prefer.py wifi-order.json lynx-wifi-prefer.initd | $LS '...'
```
In practice `add_networks.sh` reads the two keys from stdin (`. /dev/stdin`),
so it is sent as one stream: `cat keys.env | $LS "sh -c '$(cat add_networks.sh)'"`.
Then on Lynx:
```sh
install -m 0755 wifi_prefer.py /usr/local/libexec/lynx/wifi_prefer.py
install -m 0644 wifi-order.json /etc/lynx/wifi-order.json
install -m 0755 lynx-wifi-prefer.initd /etc/init.d/lynx-wifi-prefer
rc-update add lynx-wifi-prefer default && rc-service lynx-wifi-prefer start
```

## Verify

```sh
wpa_cli -s /run/lynx -p /run/wpa_supplicant -i wlan0 list_networks   # 0 Noobia, 1 MTEL-4064, 2 M-Tel_1F6C
NOOBIA_WIFI_ORDER=/etc/lynx/wifi-order.json python3 -I /usr/local/libexec/lynx/wifi_prefer.py \
  --device wlan0 --backend wpa --ctrl /run/wpa_supplicant --client-dir /run/lynx --once
#   -> {"tier": "prefer", "action": "none"}
rc-service lynx-wifi-prefer status                                    # started
tail -2 /var/log/lynx-wifi-prefer.log                                 # "[wifi-prefer] started on wlan0 (wpa) ..."
```

## Disable and rollback

```sh
rc-service lynx-wifi-prefer stop; rc-update del lynx-wifi-prefer default   # disable switch
rm /etc/init.d/lynx-wifi-prefer /usr/local/libexec/lynx/wifi_prefer.py /etc/lynx/wifi-order.json
cp -p /etc/lynx/wpa_supplicant.conf.bak-gwyn-20261212 /etc/lynx/wpa_supplicant.conf
wpa_cli -s /run/lynx -p /run/wpa_supplicant -i wlan0 remove_network 2   # and 1; set_network 0 priority 0
```
Nothing here restarts wpa_supplicant, so rescue SSH is never at risk.
Attendance: none. If wlan0 were lost, `lynx-wifi-recover` reassociates and
the 1F6C and Noobia blocks stay enabled.
