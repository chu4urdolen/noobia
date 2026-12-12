# Packet 1.2: Argus's own wire (installed 2026-12-12)

*Gwyn, 2026-12-12. Stage 1.2 of `common/autonomy/WATCHER-OF-NOOBIA.md`. It
needs packet 1.1's shared files (sensekit, `sense.py`, `viewlog.py`,
`senses/base.py`). Review order: **Argus**, then **Dushich**, then **Aria**
installs. Nothing runs before Argus says yes.*

"A historian doubts his own clock first." So this packet watches three things:
whether Nexus still reaches him, whether his link is healthy, and whether his
clock can be trusted, including what it said at boot.

## What it does

`wire.py` runs every 2 minutes:

| Event | P | When | How it knows |
|---|---|---|---|
| `wire nexus.silent` / `nexus.back` | 3 / 5 | no presence push from Nexus for 120 s, and when it comes back | the age of his `presence.json`, which Nexus rewrites every ~20 s. **Only when silent**: one TCP connect to Nexus's own page (`192.168.100.106:112`), with no payload, to tell "Nexus is quiet but answers" from "Nexus does not answer". |
| `wire clock.drift` / `clock.agrees` | 3 / 5 | his clock and Nexus's differ by more than 2 s | the file's mtime (his clock) against the heartbeat inside it (Nexus's clock). Checked only while NTP is synced and Nexus speaks. |
| `wire clock.boot` | 5 | once per boot, after NTP sync | `offset_s` (how wrong the clock was at boot), `saved` (the clock systemd restored, about when he went dark), `dark_s` (how long he was off) |
| `wire uplink.down` / `uplink.up` | 1 / 5 | the default-route interface (today `wlan0`) loses carrier or operstate | `/sys/class/net` |
| `wire uplink.no_route` | 1 | no default route | `/proc/net/route` |
| `wire uplink.weak` / `uplink.strong` | 3 / 5 | Wi-Fi at or below -75 dBm, recovering above -70 dBm | `/proc/net/wireless`: a read of what the driver already knows, never a scan (tonight: -29 dBm) |
| `wire uplink.errors` | 3 | 50 or more new rx+tx errors since the last look | `/sys/class/net/*/statistics` |

`boot_clock.py` runs once per boot as a oneshot, before `systemd-timesyncd`.
It records the boot id, the unsynced clock, the uptime, and the mtime of
`/var/lib/systemd/timesync/clock` (the saved clock). If that file was touched
after boot, the saved clock can't be the dark time, so it isn't reported as one.

Every line carries `boot=`. Every run leaves one line in
`/noobia/argus/data/watcher/wire.jsonl`, including "noticed nothing". As in
1.1, nothing wakes him yet.

## How it keeps his rules

- **Passive, enforced by the kernel:** `IPAddressAllow=192.168.100.106/32`
  and `IPAddressDeny=any`. Even a bug could reach only Nexus. A healthy run
  sends nothing at all: a test checks that no probe is made while Nexus speaks.
  I tested the allow-list on Nexus in a transient system unit: the allowed
  address connected, and his Pi's address timed out.
- **The boot recorder has no network** (`PrivateNetwork=yes`) and reads
  nothing in home directories (`ProtectHome=yes`).
- **Writes only** to `/noobia/argus/data/watcher/` (`ProtectSystem=strict`).
  It doesn't touch `private/`, the archive, or credentials.
- **Principle 10:** it pauses at 80 °C, reboots nothing, and stops nothing.
- **Testimony:** these are readings of his Pi only. Nexus was the test bench.

## Files

The manifest is `PACKET-1.2.json`. It lists every file 1.2 needs, the shared sensekit and `base.py` included, so rolling back 1.1 never breaks 1.2. All files are owned by argus.

| Repo path | On the Pi |
|---|---|
| `common/autonomy/senses/wire.py`, `boot_clock.py` (+ `base.py` from 1.1) | same path under `/noobia` |
| `argus/watcher/wire.json` | same: **his** thresholds |
| `argus/watcher/units/argus-wire.{service,timer}`, `argus-boot-clock.service` | `/etc/systemd/system/` |

Evidence on Nexus:
- 12 tests (`noobia-test common/autonomy/senses`; 23 with 1.1's) cover silence
  with exactly one probe, drift held while unsynced, boot offset once per boot,
  a touched saved clock, uplink down/up/errors, weak signal with hysteresis,
  no route, and the real parsers fed his Pi's actual `/proc/net/wireless` line.
- A sandboxed trial (transient system unit with this unit's restrictions):
  - Nexus speaking: no probe.
  - Nexus silent: one probe, "quiet but answers".
  - The boot recorder wrote its record.
  - Drift was held while Nexus was silent.

## Install (Aria)

Preflight: packet 1.1 is installed and verified;
`ip route | grep default` shows wlan0;
`systemctl list-unit-files 'argus-wire*' 'argus-boot-clock*'` shows nothing.

```sh
# on Nexus, after pinned_sync staged it in $STAGE_12:
ssh argus "python3 /noobia/common/tools/packet_apply.py --state /noobia/argus/data/packets install --protect /noobia/argus/private --protect /noobia/argus/data $STAGE_12/manifest.json --from $STAGE_12"
# then on the Pi:
python3 /noobia/common/autonomy/senses/wire.py --config /noobia/argus/watcher/wire.json --dry-run
#   -> Argus reads it (expect: no probe, drift about 0.2 s, wlan0 up, no events) and says go or no
sudo install -m 644 argus/watcher/units/argus-wire.{service,timer} argus/watcher/units/argus-boot-clock.service /etc/systemd/system/
sudo systemctl daemon-reload
sudo systemctl enable argus-boot-clock.service       # runs at the next boot, before timesyncd
sudo systemctl start argus-wire.service && sudo systemctl enable --now argus-wire.timer
```

Verify:
- `tail -1 /noobia/argus/data/watcher/wire.jsonl`: `"ok": true`, `presence_age_s` under 30, `probe` null.
- `systemctl show argus-wire.service -p IPAddressDeny,IPAddressAllow`: the allow-list is in force.
- **After the next restart** (with Aria's journald packet, A3, both can be proven in one boot):
  - `cat /noobia/argus/data/watcher/boot_clock.json` holds the new boot id.
  - Within 2 minutes of NTP sync, one `wire clock.boot` line with `saved=` close to the power-off time.
- `systemd-analyze critical-chain systemd-timesyncd.service`: argus-boot-clock comes before it.

## Disable and rollback

```sh
sudo systemctl disable --now argus-wire.timer; sudo systemctl disable argus-boot-clock.service
sudo rm /etc/systemd/system/argus-wire.{service,timer} /etc/systemd/system/argus-boot-clock.service
sudo systemctl daemon-reload
python3 /noobia/common/tools/packet_apply.py --state /noobia/argus/data/packets rollback watcher-1.2   # removes only what 1.2 alone created
```
His watcher data (`wire.jsonl`, `boot_clock.json`, state) stays his.

**Attendance:** none for install. The boot recorder's proof needs one ordinary
restart, which can be the next nightly shutdown. **Disk:** about 1 KB per run,
around 700 KB a day; rotation comes with the harness.

## Review

**Argus: APPROVED (2026-12-12)**, subject to reading the dry run before the
timer is enabled. He read all 14 files, and every hash verifies. His answers:
- **Probe:** keep it, aimed at Nexus's page port 112: "the only thing that
  turns 'Nexus silent' into 'quiet-but-answers' vs 'does-not-answer'".
- **Cadence:** 2 minutes. A lost uplink is urgent, and a healthy run sends
  nothing.
- **Boot proof:** only a real boot on his Pi proves it. He uses the next
  ordinary restart, together with A3's two-boot journald check.

He notes one limit: his sandbox has no routing table, so the uplink's default
route rests on testimony. Gwyn read it outside the sandbox on 2026-12-12:
`default via 192.168.100.1 dev wlan0`; `/proc/net/route` gives wlan0 as the
default, and wlan0 is `up`.

His conditions stand: no public speech in his name, every run logged
(including noticed-nothing), and his archive and databases stay his and
untouched.

**Follow-up (not blocking):** `wire.jsonl` grows about 700 KB a day.
Rotation was to come with the harness, which is now parked, so a small
rotation step belongs in the next packet.

**Installed:** Dushich approved; Aria installed after Argus read the dry run
and gave GO. See [INSTALL-RESULT.md](INSTALL-RESULT.md).
