# Nexus network configuration

> **Current layout (2026-12-12, Tom's Wi-Fi order):** `common/network/README.md`
> is the source of truth. Nexus: `wlx20e017103ffb` on MTEL-4064 (`.106` + `.150`,
> falls back to M-Tel_1F6C keeping `.106`, `noobia_wifi_prefer` returns it),
> `wlx40a5ef5f66f1` on M-Tel_1F6C (`.6`, second internet route, metric 200);
> Nexus answers on both LANs (`noobia_dual_lan`). `noobia_wifi_guard` and the
> `Noobia fallback AP` profile are retired. Everything below this box is
> history from before 2026-12-12 and no longer describes the live setup.

Verified on 2026-10-06 after a duplicate-address conflict with Syra.

**Layout since 2026-12-07 20:52 (Gwyn, at Tom's request):** the little `Noobia`
router repeats `MTEL-4064` (before: `M-Tel_1F6C`). Nexus's main internet is
Noobia -> MTEL-4064 (metric 100). Its second adapter stands by on `M-Tel_1F6C`
(profile `Noobia fallback uplink 1F6C`, metric 200). Noobia kept its name,
password and `192.168.100.x`: Tom renumbered the MTEL router's LAN to
`192.168.100.1`, DHCP `.150`-`.200`. Both sources now use `192.168.100.x` with
their own `.1` (MTEL `18:d2:76:d6:40:64`, 1F6C `48:ad:08:d8:1f:6c`), so add
`--interface`/`-I` when you mean the 1F6C one. `UPSTREAM` in
`common/services/noobia_wifi_guard.py` names what the router repeats.

**Standby checked 2026-12-09:** the 1F6C profile had a wrong password (`psk mismatch` every minute); Tom gave the
right one, it is in the NetworkManager profile only, and the uplink got `.7` with internet.

**Fallback AP (2026-12-07, Tom's request).** When the Noobia router stops
beaconing for about a minute or two, `noobia_wifi_guard.service`
(`common/services/noobia_wifi_guard.py`) turns the LAN adapter into the `Noobia`
AP: same name, password and subnet. Nexus keeps `.106` and stands in for the
gateway `.1`. Internet is MTEL-4064, otherwise M-Tel_1F6C. When the router is
seen again, Nexus goes back to being a client. Noobs keep their addresses: the
guard pairs contact-book addresses with the hardware addresses it sees and
reserves them in the fallback DHCP (a Noob must have been online once; Rose,
`.108`, was not seen yet). Devices wired to or joined to the MTEL or 1F6C routers,
such as the Hue bridge, are not reachable through the fallback AP.
Set up again with `common/services/noobia_ap_setup.sh`; switch off with
`touch /noobia/config/noobia-ap-off`; watch with `journalctl -u noobia_wifi_guard`.
Real outage drill 2026-12-07 19:16 (Tom unplugged the router): AP up in about two
minutes; Argus (`.105`) and Lynx (`.107`) joined with their own addresses and had
internet through MTEL-4064. The 1F6C uplink was checked from Nexus only, without a
client. Switching the hotspot off in the desktop's Wi-Fi menu stops the AP; the
guard brings it back in about two minutes.

**Keep the MTEL router's Wi-Fi on channel 6** (the repeater follows it). On channel
1, from 20:52 to 22:04 on 2026-12-07, Lynx could not be reached although her
`wpa.log` shows her associated again on the third try and no disconnect after
that; she came back within seconds of the change to channel 6. Cause not proven.
`lynx-wifi-recover` checks only carrier and address, so it cannot see such a link.

The little `Noobia` router is a Wi-Fi repeater with a web page on port 80. Its own
address comes from the upstream DHCP. Its setup wizard (`wiz_rep.htm`) writes the
upstream password over Noobia's own one: keep `WPAPSK1Temp` and `WscNewKey2` on
the Noobia password, or every Noob is locked out. The Hue bridge
(`ec:b5:fa:90:38:92`) moved from 1F6C (`.5`) to MTEL and had `.152` at 21:07.

| Role | Wi-Fi | Adapter | Address |
| --- | --- | --- | --- |
| Noobia LAN; main internet (MTEL-4064) | Noobia | wlx40a5ef5f66f1 | 192.168.100.106/24, static |
| Standby internet | M-Tel_1F6C | wlx20e017103ffb | 192.168.100.7/24, DHCP |

LAN profile: `Noobia MT7612U`, UUID `dfa26e16-06b4-4746-95fd-4ad3bbc57f63`.
Gateway: `192.168.100.1`; route metric 100; automatic connection enabled.
DNS: `8.8.8.8` and `1.1.1.1` (Tom, 2026-11-25; was `185.82.217.89`, a dead ITLDC hosting address the big router hands out by DHCP, and `8.8.8.8`).
Cellular profile: UUID `26bbfc45-0a19-46ab-b28d-04bd8ceb53b9`, automatic
connection enabled, DHCP route metric 602 at the October verification (now 50). Both adapters
remained connected, and HTTPS was tested independently through each.

Argus's saved SSH address is `192.168.100.105`; Nexus was assigned the adjacent
`.106`. Nexus's Council contact book now lists Argus at `.105` and Noob/Aria at
`.106`. Its service configuration also records `.106` and the correct LAN MAC.
Original Council configurations were backed up under
`/var/backups/noobia-council-addresses-20261006-204022/`. Argus is offline.

Syra is reported by Noob at `192.168.100.7`. This address no longer belongs to
Nexus. Noob verified Syra's ED25519 fingerprint locally:
`SHA256:TMv9fSll2eSGp+ZpuLziYgqG3g5ruz5fft+2QZLbhSM`.
The `.7` trusted host record was updated with a backup in
`/noobia/state/known_hosts-before-syra-20261006`. The saved `rose` SSH login
works and identifies the host as `syra`, running Debian 13 on a Raspberry Pi.

The `M-Tel_1F6C` access point gave ARP responses but neither LAN pings, SSH, nor
HTTPS worked. Switching the LAN adapter to the saved `Noobia` access point
restored router pings, SSH reachability to `.7`, and HTTPS at `.106`.

Automatic connection was disabled for the obsolete `M-Tel_1F6C`,
`M-Tel_1F6C 1`, and old `Noobia` profile (the latter used `.6` on the cellular
adapter). Their profiles remain available for manual recovery.
Both temporary rollback timers are inactive. Original settings and recovery
scripts are under `/noobia/state/nexus-network-20261006/` and
`/noobia/state/nexus-network-lan-20261006/`; running them would restore earlier
settings and can reintroduce the conflict, so inspect them before use.
