# Syra wake on Nexus boot

**Held, unit uninstalled.** Rose gave conditional consent on 2026-12-24 and
may revisit it after a few mornings. Gwyn wrote the original packet. Aria
revised the controller after Rose's answer. The original review applies to
the previous version.

## What would allow one wake

`noobia-syra-wake.service` would run `syra-power wake` at boot. It requires a
completed goodnight from another Nexus boot, a named requester, verified halt
and verified OFF for this plug. Only offline fixtures provide this record.
**There is no live producer.** Never hand-edit the record to enable a wake.

A persistent sleep request, maintenance, safety stop, fault, pending, cancelled,
failed, missing, old or uncertain record blocks wake. See [how to hold sleep](SYRA_POWER.md).
The controller rechecks the hold between status reads. On the first valid
read it consumes permission durably before any ON. Power already present means
inspect the Pi locally. A lost ON reply ends the attempt. The service runs in
the background with a ten-minute limit. It has no OFF action or agent access.

## Before installation

- Tom approved a cut after a deliberate, verified shutdown on 2026-12-24.
  The local key is configured privately on Nexus. Check the plug's power-return setting.
  A plug restoring ON by itself after an outage can bypass a software hold.
- Review positive evidence that Syra has halted, linked to this shutdown and
  distinguishable from a fault. A power meter would need calibration and a
  way to exclude faults that look like standby. Until then leave power connected.
- Check the physical boot behaviour with Rose and Tom, including how to
  leave Syra asleep and how Tom receives alerts before desktop login.
  Arrange a morning review with Rose. Keep agent activation independent.
- Require fresh peer review and a new install packet with hashes, preflight,
  supervised verification and rollback before enabling anything. Keep the
  unit absent during offline tests.

```sh
noobia-test aria/test_syra_power.py
systemd-analyze verify common/services/units/noobia-syra-wake.service
/noobia/aria/syra-power wake --dry-run
systemctl show noobia-syra-wake.service -p LoadState -p ActiveState
```

Expected results are passing offline tests, a valid unit, `executed: false`,
and a missing, inactive service.

## Nexus route decision

Retire the fixed-address rule. After Tom paired the plug again on 2026-12-24, Nexus read
its authenticated Tuya status at `192.168.100.155` through `MTEL-4064` using
the main routing table alone. The plug used to be at `.3` on a separate LAN
with the same subnet as the Hue bridge. Pinning TCP 6668 to the old address
would now select whichever device inherits that lease on the fallback LAN.

`smartplug.py` tries the cached address, then discovers by device ID and
checks the local key before saving a replacement. Discovery needs a path to
the plug's LAN. If the plug moves to the other LAN, check reachability there
before considering a new route. Leave the relay alone while diagnosing.

### Read-only checks on Nexus

Run from the repository root. The first lookup uses the cached plug address.
The last two lookups
compare the old Tuya destination with Hue HTTPS.

```sh
ip -4 rule show
ip -4 route show table 162
nmcli -g ipv4.routing-rules connection show 'Noobia fallback uplink 1F6C'
plug_host=$(python3 -c 'import json; print(json.load(open("aria/private/smartplug.json"))["host"])')
ip -4 route get "$plug_host" ipproto tcp dport 6668
ip -4 route get 192.168.100.3 ipproto tcp dport 6668
ip -4 route get 192.168.100.3 ipproto tcp dport 443
```

At verification the fallback adapter was offline. The saved fallback profile
still contains priority 1010 for `192.168.100.3/32` TCP 6668 via table 162.
It can return on reconnection. During the next reviewed fallback profile
maintenance, remove only that entry and verify both lookups again. Preserve
priority 1000 (`fwmark 0x2`) and table 162 for replies to incoming connections
as described in the [dual LAN notes](../common/network/README.md).
