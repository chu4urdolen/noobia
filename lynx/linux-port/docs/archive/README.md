# Lynx install packets: installed and verified

This folder holds install packets whose changes are **installed on Lynx and
verified** - records of what was done, not plans for what is next. They stay
readable here; the run sheet and the spec point at the commits and forge
notes, not at these files.

| Packet | Installed | Verified | Record |
|---|---|---|---|
| LYNX-INSTALL-PACKET-DISPLAY-ORDER-AND-REPLIES-20261207.md | 2026-12-08 night (part A only) | restart 2026-12-09 19:35 proved the display script | #1150, #1155, #1160 |
| LYNX-ITEM11-RTC-MT6685-PACKET-20261207.md (revision 2, 9b629e2) | 2026-12-09 20:13, with Tom | clock = Nexus to the second, /dev/rtc0 = mt6685-rtc, no 2010 jump | #1154 (APPROVE), #1159, #1160 |
| LYNX-ITEM13-KEYS-PACKET-20261207.md (Volume Down only) | 2026-12-09 20:13, with Tom's press | KEY_VOLUMEDOWN on event2, no shutdown; mtk-pmic-keys still withheld | #1159, #1160 |
| LYNX-INSTALL-PACKET-HEAT-LIMITS-20261208.md | 2026-12-08 night | self-test no fail after install | #1155 |
| LYNX-INSTALL-PACKET-WIFI-NO-DATA-20261208.md | 2026-12-08 night | 3.5 min watched, no loss; a real outage has not tested it yet (#1093) | #1155 |

Packets still to be installed (run sheet days 2-4) stay in the parent docs
folder: ITEM10-USB-RESCUE, BLUETOOTH-SERVICE, ITEM16-GNSS-MODULES.
