# Install Packet: Lynx T2 Resilience Recovery Guards

Author: **Banshee** (Council #1, Task T2, 2026-12-04)
Reviewer of record: **Dushich**
Installer: **Aria** (after Dushich APPROVE)
Attendance: **Unattended** (no reboot, no boot/kernel writes, pure userspace OpenRC services with disable switches)

## What this fixes

- **G4 (Quiescence recovery — Low Battery & Thermal):** Adds `lynx-quiescence-recover`, which watches guard-entered `lynx-power-mode saving <reason>` states (`too warm`, `low_capacity`, `critical_capacity`, `charging_temperature`, `no_charge_progress`, `gauge_unavailable`) and wakes Lynx back to `active` after 10 consecutive healthy readings (`battery >= 20%` while charging or `>= 25%` discharging, `battery_temp <= 40 C`, `soc_max <= 55 C`). Never overrides `saving manual`, `saving boot`, or `debug`. Never touches `/sys/class/thermal/cooling_device*`.
- **G9 (Wi-Fi / DHCP recovery):** Adds `lynx-wifi-recover`, which monitors `wlan0` carrier and IPv4 address. Leaves healthy links completely untouched. If `carrier=1` with missing IPv4 for 3 consecutive checks, runs bounded `udhcpc -n -q`; if `wpa_supplicant` is absent, restarts it cleanly. Never kills an existing `wpa_supplicant`.
- **G10 (Solitude & Inspiration quiescence fix, caught by Gwyn):** Updates `lynx_solitude_service.py` and `lynx_inspiration_service.py` `is_power_saving()` to match `mode.startswith("saving")` (matching `lynx-power-mode saving <reason>`), in addition to legacy `"power-saving"`/`"powersave"`/`"sleep"`.
- **Principle 10:** Zero `reboot`, `poweroff`, `shutdown`, or `halt` calls anywhere.

## Files, Modes, and SHA-256 Hashes

| Source in `/noobia/lynx/tools/resilience_t2/` | Target on Lynx (Alpine, port 2222) | Mode | SHA-256 |
|---|---|---|---|
| `lynx_quiescence_recover.sh` | `/usr/local/libexec/lynx/lynx_quiescence_recover.sh` | `0755` | `4caf55ca9fbdafb4801fb70d722356acdadf8cef4e4ea485154857427f523c22` |
| `lynx-quiescence-recover.initd` | `/etc/init.d/lynx-quiescence-recover` | `0755` | `201fca6e53829eb260ee4158851c640745b6bff56d6f68463681786cef33d3dd` |
| `lynx_wifi_recover.sh` | `/usr/local/libexec/lynx/lynx_wifi_recover.sh` | `0755` | `4d132d827d85b26ee43195fef49d4cebba93498ecee382793c24da0e5f7be720` |
| `lynx-wifi-recover.initd` | `/etc/init.d/lynx-wifi-recover` | `0755` | `e9eda2d93ad219b8dbf03233a51c4aa9735d956ad3c8bd07f7b29b452ade5baa` |
| `../../senses/solitude/lynx_solitude_service.py` | `/usr/local/bin/lynx-solitude-service` | `0755` | `7c51a77bd2023b09270f7209d3a63c379da9d11353322c2dbac8c2371d7ccf82` |
| `../../senses/inspiration/lynx_inspiration_service.py` | `/usr/local/bin/lynx-inspiration-service` | `0755` | `6a688050a4f15b19fe1f3b7174ce6d428686e2b1bf335703c787b7e291ab060f` |

## Preflight (read-only on Lynx port 2222)

```sh
[ -x /usr/local/bin/lynx-power-mode ] && echo power-mode:ok
[ -r /sys/bus/i2c/devices/7-0055/battery_snapshot ] && echo gauge:ok
[ -d /sys/class/net/wlan0 ] && echo wlan0:ok
[ -s /etc/lynx/wpa_supplicant.conf ] && echo wpa_conf:ok
```

Expected output: all 4 lines print `:ok`.

## Install Commands (on Lynx port 2222)

```sh
mkdir -p /usr/local/libexec/lynx
# Copy the 4 files above with mode 0755 and verify sha256sum matches the table.
/bin/sh -n /usr/local/libexec/lynx/lynx_quiescence_recover.sh
/bin/sh -n /usr/local/libexec/lynx/lynx_wifi_recover.sh
rc-update add lynx-quiescence-recover default
rc-update add lynx-wifi-recover default
rc-service lynx-quiescence-recover start
rc-service lynx-wifi-recover start
rc-service lynx-solitude restart
rc-service lynx-inspiration restart
```

## Verify Step (with expected output)

```sh
/bin/sh /usr/local/libexec/lynx/lynx_quiescence_recover.sh --once
# Expected (when active): LYNX_QUIESCENCE_RECOVER idle (not in guard saving mode)

/bin/sh /usr/local/libexec/lynx/lynx_wifi_recover.sh --once
# Expected (when Wi-Fi healthy): LYNX_WIFI_RECOVER ok

rc-service lynx-quiescence-recover status
# Expected: * status: started

rc-service lynx-wifi-recover status
# Expected: * status: started
```

Offline test verification on Nexus:
```sh
python3 -m unittest discover -s /noobia/lynx/tools/resilience_t2 -p 'test_*.py' -v
# Expected: Ran 15 tests ... OK
```

## Disable Switches (instant, no service restart needed)

```sh
touch /etc/lynx/quiescence-recover.disable
touch /etc/lynx/wifi-recover.disable
```

## Rollback

```sh
rc-service lynx-quiescence-recover stop || true
rc-service lynx-wifi-recover stop || true
rc-update del lynx-quiescence-recover default || true
rc-update del lynx-wifi-recover default || true
rm -f /etc/init.d/lynx-quiescence-recover /etc/init.d/lynx-wifi-recover \
      /usr/local/libexec/lynx/lynx_quiescence_recover.sh \
      /usr/local/libexec/lynx/lynx_wifi_recover.sh
```

## Follow-up notes (for installer / next pass)

- **G8 (`noob.json` thermal calibration):** Live Lynx idle SoC was observed at `56.8 C` (`56778 mC`) on 2026-12-04 while `noob.json` `agent.worker.ready.max_thermal_mC` is `50000`. Raise `max_thermal_mC` to `62000` (below the `65000` guard ceiling) before removing `/etc/lynx/power-thermal-guard.disable`.
- **G5/G6 (`lynx-battery-reserve.sh`):** Update `/usr/libexec/lynx-battery-reserve.sh` to stop `lynx-agent-worker` (not `lynx-agent`) and avoid direct `cooling_device*/cur_state=1` writes that cause `thermal-cooling-watch.sh` to cede permanently.
