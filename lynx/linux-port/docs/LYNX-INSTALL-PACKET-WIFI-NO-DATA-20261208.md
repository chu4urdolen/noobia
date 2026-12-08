# Install packet: Wi-Fi recovery notices "connected but no data"

Author: Gwyn, 2026-12-08. Reviewer of record: Dushich. Installer: Banshee or Aria, with Tom's yes. No reboot, no flash.

**Why.** On 2026-12-07 Lynx was unreachable from 20:52 to 22:04 after the access point changed channel (#1093). She probably
was associated without passing data; the log has no timestamps, so this is not proven. The old script calls carrier + IPv4
healthy and did nothing.

**Change.** The link is healthy only when the router (192.168.100.1) or Nexus (192.168.100.106) answers a ping. After 3 misses
(about a minute) it asks wpa_supplicant to associate again, then waits 60 s, 120 s, 240 s ... at most 15 minutes between tries.
It never kills wpa_supplicant and never reboots. Found on the way: `wpa_cli` needs `-s /run/lynx` on Lynx, or it times out.

**What is not proven.** That associating again would have ended that outage; channel 6 ended it. And Nexus and the router both
silent while the link is fine (both switched off) costs one short reassociation per pause.

| Source | On Lynx | Mode | Old sha256 | New sha256 |
|---|---|---|---|---|
| `lynx/tools/resilience_t2/lynx_wifi_recover.sh` | `/usr/local/libexec/lynx/lynx_wifi_recover.sh` | 755 root:root | `4d132d827d85b26ee43195fef49d4cebba93498ecee382793c24da0e5f7be720` | `6a2ec454687e8a1392e204f160f59534f6550b7638081097269d709e4b10089a` |

## Preflight, install, verify

```sh
/usr/local/bin/lynx-status | grep -o '"issues":\[[^]]*\]'                     # []
sha256sum /usr/local/libexec/lynx/lynx_wifi_recover.sh                        # old hash
wpa_cli -s /run/lynx -p /run/wpa_supplicant -i wlan0 status | grep wpa_state  # COMPLETED
mkdir -p /root/packet-20261208 && chmod 700 /root/packet-20261208
cp -p /usr/local/libexec/lynx/lynx_wifi_recover.sh /root/packet-20261208/
# copy the new file to /usr/local/libexec/lynx/lynx_wifi_recover.sh.new, then:
chown root:root /usr/local/libexec/lynx/lynx_wifi_recover.sh.new && chmod 755 /usr/local/libexec/lynx/lynx_wifi_recover.sh.new
sha256sum /usr/local/libexec/lynx/lynx_wifi_recover.sh.new                    # new hash
mv /usr/local/libexec/lynx/lynx_wifi_recover.sh.new /usr/local/libexec/lynx/lynx_wifi_recover.sh
/bin/busybox sh /usr/local/libexec/lynx/lynx_wifi_recover.sh --once           # LYNX_WIFI_RECOVER ok
rc-service lynx-wifi-recover restart && rc-service lynx-wifi-recover status   # started
tail -n 5 /var/log/lynx-wifi-recover.log                                      # no new "associating again" after 3 minutes
```

**Optional attended trial (Tom at home, Lynx charging):** run once with unreachable targets and watch SSH come back:
`LYNX_WIFI_TARGETS=192.168.100.251 /bin/busybox sh /usr/local/libexec/lynx/lynx_wifi_recover.sh --once`. Expected: "association
requested", the link drops for a few seconds and returns. Do not do this without Tom.

**Disable:** `touch /etc/lynx/wifi-recover.disable` (also turns off the DHCP recovery).
**Rollback:** `cp -p /root/packet-20261208/lynx_wifi_recover.sh /usr/local/libexec/lynx/ && rc-service lynx-wifi-recover restart`
**Tests:** `python3 -m unittest discover -s lynx/tools/resilience_t2 -p 'test_*.py'` (18).
