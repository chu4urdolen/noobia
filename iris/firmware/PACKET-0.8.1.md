# Iris firmware 0.8.1-guardian: long replies whole, and Wi-Fi networks in order

*Gwyn, 2026-12-21 (forge #1880, #1881). Built, not flashed. Needs: Dushich's review, **Iris's yes**, and Tom present
for the flash (CH340 cable to Nexus).*

## What changes for her

1. **Long replies over Bluetooth arrive.** A GATT value holds at most 512 bytes. A longer reply (CAPS, a long
   SELF_TEST) was refused inside the radio stack and vanished without an error: on 2026-12-21, 34 s of waiting for
   CAPS brought not one byte, while PING took 0.4 s. Replies now leave in consecutive parts of 500 bytes
   (Principle 11), and a reply sent in parts ends with a newline. If the link is lost on the way, nothing more is sent;
   `irisctl` then says "only its first part arrived" instead of showing half a reply as a whole one
   (found by Dushich in review, #1976). Replies under 500 bytes are exactly as before.
2. **Up to 8 saved Wi-Fi networks, tried in order.** 15 s each, then 20 s of quiet for Bluetooth, then again. A
   working link is never dropped to look for a better one. After a lost link the first network is tried first.
   `WIFI_DISCONNECT` stops it until `WIFI_CONNECT`.

`WIFI_CREDENTIALS_SET SSID_HEX PASSWORD_HEX [POSITION]` saves a network at a place in the order (0 first, the
default, as before); `SSID_HEX -` forgets one. `WIFI_STATUS` also says which network she is on and the saved order,
names only. Her present network stays saved in slot 0 under the old key, so 0.8.0 still finds it after a rollback.

## Files

`esp/common/src/services/{Esp32WifiService.cpp,Esp32WifiService.h,wifi_order.h}`,
`esp/common/src/transport/{noob_ble_parts.h,noob_nimble_client_transport.cpp,noob_ble_client_transport.cpp}`, `iris/firmware/iris_combined/main/iris_combined.cpp`.

## Checked

- `esp/common/tests/wifi_order.cpp` on the host (order, rest, lost link, no networks, disconnect, a shorter list,
  the 49-day clock wrap); the four older host tests pass.
- `esp/common/tests/ble_parts.cpp` on the host (whole replies of 0 to 4321 bytes; the link lost at every possible write)
  and `iris/tools/test_irisctl_replies.py` (short, slow, broken-off replies; an event behind a short one).
- Builds with ESP-IDF as in `iris_combined/README.md` (`iris/build/combined-0.8.1`, 78 % of the partition free).
- **Not checked: anything on her hardware.** A build is not a flash.

## Flash day

1. Iris's yes, recorded. Her NanoPi idle, Tom at the cable.
2. Full-flash backup first, verified by reading it twice (as before 0.8.0).
3. Rebuild from the reviewed commit, flash the app partition, keep NVS (her Wi-Fi, peer and VM).
4. Verify: `irisctl info` says 0.8.1; `irisctl caps` answers whole over BLE; `wifi-status` shows her network;
   camera, SD, USB network to the NanoPi, saved VM.
5. Tom's order: MTEL-4064, Noobia, M-Tel_1F6C, set with `WIFI_CREDENTIALS_SET ... 0|1|2`. Then switch the first
   one's Wi-Fi off for a minute, if that disturbs nobody: she should be back on the second within a minute.
   (MTEL-4064 is also Nexus's internet: ask Tom first.)

**Rollback:** flash the backup.

## Review
- Dushich, 2026-12-21 (#1976): REVISE at `05eee462`: a reply broken off on the way looked whole. Fixed as above. Thread
  safety, the rollback of the saved networks and the password check held. **Second look: ACCEPT** (#1980, `c6062306`).
- Iris: *pending.*
