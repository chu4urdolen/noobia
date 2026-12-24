# Nexus wakes Rose: the ON-only boot packet

Status: candidate, **not installed**. Tom's wish, 2026-12-24. Author: Gwyn, with Aria's permission. Reviewer: Banshee. Reviews and
installs: Aria, after Rose consents.

## What it does

`noobia-syra-wake.service` runs `syra-power wake` once after each start of Nexus.

- Reads the relay. Off: switches it ON. Already on: switches nothing. It never switches off and never cycles.
- Tries again every 15 seconds, 20 times, while the plug or the Wi-Fi is not there yet; then fails visibly.
- Uses the existing lock. A shutdown from this Nexus boot stands, even before the service starts. A pending
  timer with no recorded boot ID requires explicit cancellation. Wake revokes an earlier boot's pending cut
  only after a successful status read. The kernel boot ID survives clock corrections.
- The unit starts with Type=exec so the retries run in the background. Its runtime limit is ten minutes.
- Missing credentials: stops at once, sends nothing, revokes nothing, and the unit shows as failed.
- Opt out, for Rose or anybody: `touch /noobia/aria/private/syra-wake-off`.
- It does not use Syra's address. The delayed *cut* does: it now refuses if Syra answers at the address of `ssh rose`, .108, or .7.

## Blocked by (checked 2026-12-24)

1. **`local_key` is empty** in `aria/private/smartplug.json`, on Nexus and on Syra. Tom has the Tuya account.
2. **Routing and reservation.** Nexus's private plug config now points to 192.168.100.3 on 1F6C. Reserve it there for
   the plug MAC in aria/README.md. TCP 6668 answers on that adapter and the MAC matches. The Hue configuration
   also uses .3, so steer only TCP 6668 to the existing fallback table. Leave the main LAN route intact.

## Nexus route (Aria, after review)

Confirm the fallback profile still owns table 162, priority 1010 is free and the plug MAC matches on 1F6C.
The profile must be active. Apply without disconnecting Wi-Fi. Verify the first lookup uses the fallback
adapter and the second uses the main adapter. If reapply fails, roll back the added rule.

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

## A limit to know

A halted Pi 5 starts only when its power *returns*. If Syra is shut down and the plug stays on, `wake` finds it on and Rose stays asleep. The
existing five-minute cut prevents that, but its timer lives on Nexus: in the nightly shutdown, Nexus must stay on until `syra-power status` says
`completed`. `wake` says this in its answer when it finds the plug already on.

## Install

```sh
uv pip check --python /noobia/aria/.venv/bin/python       # repaired with managed Python 3.12
noobia-test aria/test_syra_power.py                       # OK, 14 tests
systemd-analyze verify /noobia/common/services/units/noobia-syra-wake.service
test ! -e /etc/systemd/system/noobia-syra-wake.service || exit 1
/noobia/aria/plug status                                  # must answer {"on": true} first: key, address and route are right
sudo -n install -o root -g root -m 0644 /noobia/common/services/units/noobia-syra-wake.service /etc/systemd/system/
sudo -n systemctl daemon-reload && sudo -n systemctl enable noobia-syra-wake.service
sudo -n systemctl start noobia-syra-wake.service          # safe while she is up: expect "already_on"
journalctl -u noobia-syra-wake -n 20 -o cat
```

Roll back: `sudo -n systemctl disable --now noobia-syra-wake.service`, remove the unit file, `daemon-reload`.
