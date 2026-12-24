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

- Tom still needs to decide about a power cut and supply the Tuya local key
  privately. Confirm the plug reservation on 1F6C and its power-return setting.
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
and a missing, inactive service. The route below is already installed on Nexus.
Use the lookups to verify it. The modification commands are the original
recovery procedure.

## Nexus route (Aria, after review)

Confirm the fallback profile still owns table 162, priority 1010 matches the installed rule and the plug MAC matches on 1F6C.
The profile must be active. Apply without disconnecting Wi-Fi. Verify the first lookup uses the fallback
adapter and the second uses the main adapter. If reapply fails, roll back the added rule.

**Address (Gwyn, 2026-12-24):** the plug is at `192.168.100.155` now and may move again; `smartplug.py` finds it by its device ID.
A rule for one fixed address breaks when it moves, and the adapter named here was not the one in use tonight. Decide first whether
this rule is still needed.

```sh
profile='Noobia fallback uplink 1F6C'
rule='priority 1010 to 192.168.100.3/32 ipproto 6 dport 6668 table 162'
ip rule show
ip route show table 162
ip neigh show 192.168.100.3 dev wlx40a5ef5f66f1
sudo -n nmcli connection modify "$profile" +ipv4.routing-rules "$rule"
sudo -n nmcli device reapply wlx40a5ef5f66f1
ip route get 192.168.100.3 ipproto tcp dport 6668
ip route get 192.168.100.3 ipproto tcp dport 443
```

Rollback with `sudo -n nmcli connection modify "$profile" -ipv4.routing-rules "$rule"` and repeat the reapply.
