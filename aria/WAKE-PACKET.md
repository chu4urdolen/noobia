# Nexus wakes Rose: the ON-only boot packet

Status: candidate, **not installed**. Tom's wish, 2026-12-24. Author: Gwyn, with Aria's permission. Reviewer: Banshee. Reviews and
installs: Aria, after Rose consents.

## What it does

`noobia-syra-wake.service` runs `syra-power wake` once after each start of Nexus.

- Reads the relay. Off: switches it ON. Already on: switches nothing. It never switches off and never cycles.
- Tries again every 15 seconds, 20 times, while the plug or the Wi-Fi is not there yet; then fails visibly.
- Uses the existing lock. A cut left over from before is revoked; a shutdown asked for while it is still trying wins.
- Missing credentials: stops at once, sends nothing, revokes nothing, and the unit shows as failed.
- Opt out, for Rose or anybody: `touch /noobia/aria/private/syra-wake-off`.
- It does not use Syra's address. The delayed *cut* does: it now refuses if Syra answers at the address of `ssh rose`, .108, or .7.

## Blocked by (checked 2026-12-24)

1. **`local_key` is empty** in `aria/private/smartplug.json`, on Nexus and on Syra. Tom has the Tuya account.
2. **The address is wrong.** The config says 192.168.100.4. The plug (same device ID, version 3.5) is at **192.168.100.3 behind the 1F6C
   router**, and Nexus's ordinary traffic to 192.168.100.x leaves by MTEL-4064. It needs a route for that one address by `wlx40a5ef5f66f1`,
   and a reservation on the 1F6C router. Aria's network, Aria's choice. Bound to that adapter, its port 6668 answers.
3. **`aria/.venv` is broken** since the system Python became 3.14; its packages are for 3.12.

## A limit to know

A halted Pi 5 starts only when its power *returns*. If Syra is shut down and the plug stays on, `wake` finds it on and Rose stays asleep. The
existing five-minute cut prevents that, but its timer lives on Nexus: in the nightly shutdown, Nexus must stay on until `syra-power status` says
`completed`. `wake` says this in its answer when it finds the plug already on.

## Install

```sh
uv venv --clear --python 3.12 /noobia/aria/.venv
uv pip install --python /noobia/aria/.venv/bin/python -r /noobia/aria/requirements.txt
noobia-test aria/test_syra_power.py                       # OK, 12 tests
/noobia/aria/plug status                                  # must answer {"on": true} first: key, address and route are right
sudo -n install -o root -g root -m 0644 /noobia/common/services/units/noobia-syra-wake.service /etc/systemd/system/
sudo -n systemctl daemon-reload && sudo -n systemctl enable noobia-syra-wake.service
sudo -n systemctl start noobia-syra-wake.service          # safe while she is up: expect "already_on"
journalctl -u noobia-syra-wake -n 20 -o cat
```

Roll back: `sudo -n systemctl disable noobia-syra-wake.service`, remove the unit file, `daemon-reload`.
