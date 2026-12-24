# Noobia's Wi-Fi order

**The rule (Tom, 2026-12-12):** every Noob is on **MTEL-4064** first. The
**Noobia** repeater counts as MTEL-4064, because it extends that LAN. Only
when neither is there does a Noob fall back to **M-Tel_1F6C**, and it goes
back to MTEL-4064 as soon as that returns.

| Network | Role | Router | Priority |
|---|---|---|---|
| MTEL-4064 | preferred | `.1` = `18:d2:76:d6:40:64` | highest |
| Noobia | preferred (repeater of MTEL-4064, BSSID `90:91:64:21:0f:3d`) | same LAN | middle |
| M-Tel_1F6C | fallback | `.1` = `48:ad:08:d8:1f:6c` | lowest |

**Addresses.** Both routers use 192.168.100.0/24 with the gateway at `.1`.
Each Noob keeps its own address on either one (Argus `.105`, Nexus `.106`,
Lynx `.107`, Rose `.108`; 1F6C hands out leases from `.2` upward, so these are
free there). **They are still two separate LANs:** a Noob on 1F6C cannot reach
one on 4064. That is the cost of this simple design: during a 4064 outage,
Noobs reach each other only once they have all fallen back. Clients behind the
repeater show its MAC `92:91:64:01:0f:3d` to the MTEL router.

**Falling back** is done by each device's own network stack, through profile
priorities (NetworkManager `autoconnect-priority`, wpa_supplicant `priority`).
**Coming back** is what network stacks never do on their own, so
[`wifi_prefer.py`](wifi_prefer.py) (`noobia-wifi-prefer`) does it. The order
is in [`wifi-order.json`](wifi-order.json). While an adapter is on a fallback
network and a preferred one has been seen at signal 40 or more in three scans
in a row (60 s apart), it moves the adapter there. A failed move waits 10 min.
It never reboots or restarts anything (Principle 10).

```sh
python3 common/network/wifi_prefer.py --device wlx20e017103ffb --status   # network and tier, JSON
python3 common/network/wifi_prefer.py --device wlan0 --backend wpa --once  # one step, JSON
noobia-test common/network                                                 # unit tests
```

## Where it runs

| Noob | Adapter | Stack | Service | Packet |
|---|---|---|---|---|
| Nexus | `wlx20e017103ffb` (MT7601U, `.106` + DHCP `.150`) | NetworkManager | `noobia_wifi_prefer.service` (`common/services/units/`) | installed 2026-12-12 |
| Nexus | `wlx40a5ef5f66f1` (MT7612U) | NetworkManager | none: stays on 1F6C as a second internet route (metric 200) | — |
| Argus | `wlan0` (`.105` static) | NetworkManager | `argus-wifi-prefer.service` | `argus/network/PACKET-wifi-prefer-1.md` |
| Lynx | `wlan0` (`.107`) | wpa_supplicant + udhcpc | `lynx-wifi-prefer` (OpenRC) | `lynx/tools/wifi_prefer/PACKET.md` |
| Rose (Syra) | — | — | not yet: offline on 2026-12-12 | — |
| Iris, Lolth | ESP32 firmware | — | not yet: their Wi-Fi list is in firmware | — |

On Nexus, `MTEL-4064` (priority 100) and `M-Tel_1F6C` (priority 10) on
`wlx20e017103ffb` both carry `.106` as a second address, so Nexus keeps its
address on either. Syra now has a dedicated adapter for Lolth. Keep both
Nexus profiles for Lolth manual and the old reconnect service disabled
([procedure and rollback](../../lolth/README.md#nexus-uplink)). The older
`noobia_wifi_guard` (fallback AP) is stopped and disabled. Re-enable it only
together with a new design: it moves `wlx40a5ef5f66f1` off 1F6C.

## Nexus answers on both LANs

Nexus has one adapter on each LAN: `wlx20e017103ffb` on MTEL-4064 (`.106`,
`.150`) and `wlx40a5ef5f66f1` on M-Tel_1F6C (`.6`). Because both LANs are
192.168.100.0/24, the kernel would send every reply out the 4064 adapter.
So connections that **arrive** on the 1F6C adapter are marked
(`dual-lan.nft`, loaded by `noobia_dual_lan.service`: conntrack mark `0x2`),
and their replies use routing table 162 (`192.168.100.0/24` and default via
`.1` on `wlx40a5ef5f66f1`, rule `fwmark 0x2 lookup 162`). NetworkManager keeps
that table and rule in the `Noobia fallback uplink 1F6C` profile. Linux answers
ARP for `.106` on either adapter, so a Noob that fell back to 1F6C still finds
Nexus at `.106`.

Limit: connections **Nexus starts** go by the main table, so out through 4064.
Nexus cannot open a connection to a Noob that sits only on 1F6C, but that Noob
can reach Nexus and Nexus answers.

```sh
ip rule | grep 162; ip route show table 162; sudo nft list table inet noobia_dual_lan
ip route get 192.168.100.2 mark 2      # -> dev wlx40a5ef5f66f1 table 162
sudo systemctl disable --now noobia_dual_lan    # switch off the marks (the rule stays harmless)
```

## The better design, for later

Tom and Gwyn discussed a single Noobia router (OpenWrt, `travelmate`) that
owns 192.168.100.0/24 and does this failover once for everyone, with the two
M-Tel routers moved to other subnets. Option 3 (this page) was chosen for now.
