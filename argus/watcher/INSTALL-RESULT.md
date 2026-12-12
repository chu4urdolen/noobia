# Watcher stage 1 install result — 2026-12-12

Dushich approved packet-apply-1, 1.1, 1.2 and 1.R in forge-db argus #1342. Argus approved each packet and gave a separate GO after reading each sense's dry run. The packets were staged under `/noobia/argus/data/install-staging`; Dushich independently checked every staged file and `manifest.json` against the source hashes and modes. No staging or packet state was written under `private/`.

Aria installed the four packets in order using `--state /noobia/argus/data/packets --protect /noobia/argus/private --protect /noobia/argus/data`. On the Pi, `packet-apply list` reports all four installed. The tools packet created `common/tools/packet_apply.py`; its live SHA-256 is `0213a0ca5ffb0e30a3401df69ed84ec566f1a7e87ef446169f312d011b43f059`, mode 0755, owner argus:argus. Argus independently checked the live files against his review manifests.

| Packet | Dry run on the Pi | First live result after Argus's GO |
| --- | --- | --- |
| 1.1 capture gap | exit 0; `ok=true`, `emitted=[]`, `dry_run=true` | service exit 0; `capture_gap.jsonl` says `ok=true`, `noticed=nothing`, `synced=true`, notes have=forge, jobs failed=stuck=0; timer enabled and active |
| 1.2 wire | exit 0; `ok=true`, `emitted=[]`, `dry_run=true` | service exit 0; `wire.jsonl` says `ok=true`, `noticed=nothing`, wlan0 up, drift about 0.17 s, presence age 8.2 s; timer enabled and active; systemd shows `IPAddressAllow=192.168.100.106/32`, `IPAddressDeny=any` |
| 1.R reporter | exit 0; `ok=true`, `pending=0`, `urgent=false`, `result=nothing new` | service exit 0; `report.jsonl` says `pending=0`, `result=nothing new` at 02:23:36 UTC; timer enabled and active |

`argus-boot-clock.service` is enabled. After the next ordinary boot, verify its boot record and clock event per PACKET-1.2.md. Also verify that persistent journald shows two or more boots per the A3 follow-up. No reboot is requested solely for either check.
