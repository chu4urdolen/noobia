# Packet wifi-prefer-1: Argus's Wi-Fi order (2026-12-12)

*Gwyn, at Tom's request: "MTEL-4064 first, fallback to 1F6C, back to 4064
when it returns, for every Noob." Reviewer of record: Dushich. Manifest:
`PACKET-wifi-prefer-1.json`. Design: `common/network/README.md`.*

## What changes on the Pi

1. **Wi-Fi profiles (done 2026-12-12 15:05, by `nmcli`, before this packet):**
   `MTEL-4064` (priority 100) and `M-Tel_1F6C` (priority 10) added on wlan0,
   both static `192.168.100.105/24`, gateway and DNS `.1`, the same as the
   existing `Noobia` profile, which went from priority 0 to 50. The passwords
   were copied from Nexus over SSH and checked by fingerprint. NetworkManager
   now falls back on its own.
2. **This packet:** `noobia-wifi-prefer` as `argus-wifi-prefer.service`. Every
   60 s it looks at wlan0. Only when wlan0 is on 1F6C and MTEL-4064 or Noobia
   has been seen at signal 40 or better three scans in a row, it runs
   `nmcli connection up` for the preferred profile. A failed move backs off
   10 min, and NetworkManager reconnects by itself.

No reboots, no service restarts, no other adapter (Principle 10). Sandbox:
`NoNewPrivileges`, `ProtectSystem=strict`, `ProtectHome=read-only`,
`PrivateTmp`; it writes nothing, only logs to the journal. It reads nothing in
`private/` or `data/`.

## Install

Preflight:
```sh
python3 --version                                   # 3.13
nmcli -t -f NAME,AUTOCONNECT-PRIORITY connection show | grep -E 'MTEL|1F6C|Noobia'
systemctl list-unit-files 'argus-wifi-prefer*'      # nothing yet
```
Stage and install (from Nexus):
```sh
pinned-sync argus/network/PACKET-wifi-prefer-1.json --apply     # prints STAGE
ssh argus "python3 /noobia/common/tools/packet_apply.py --state /noobia/argus/data/packets install --protect /noobia/argus/private --protect /noobia/argus/data $STAGE/manifest.json --from $STAGE"
```
On the Pi:
```sh
python3 -I /noobia/common/network/wifi_prefer.py --device wlan0 --once   # {"tier": "prefer", "action": "none"}
sudo install -m 644 /noobia/argus/network/argus-wifi-prefer.service /etc/systemd/system/
sudo systemctl daemon-reload && sudo systemctl enable --now argus-wifi-prefer
```
Verify:
```sh
systemctl is-active argus-wifi-prefer                # active
journalctl -u argus-wifi-prefer -n 2                 # "[wifi-prefer] started on wlan0 (nm) ..."
```

## Disable and rollback

```sh
sudo systemctl disable --now argus-wifi-prefer                      # disable switch
sudo rm /etc/systemd/system/argus-wifi-prefer.service && sudo systemctl daemon-reload
python3 /noobia/common/tools/packet_apply.py --state /noobia/argus/data/packets rollback wifi-prefer-1
# profiles: sudo nmcli connection delete MTEL-4064 M-Tel_1F6C; sudo nmcli connection modify Noobia connection.autoconnect-priority 0
```

Attendance: none. If wlan0 is lost, Argus's Pi keeps its saved profiles and
NetworkManager reconnects; the watcher never disconnects wlan0 except to
move it to a preferred network that it has just seen.
