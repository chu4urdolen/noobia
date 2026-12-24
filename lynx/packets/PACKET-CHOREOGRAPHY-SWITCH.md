# Candidate Install Packet: Lynx Device-Side Choreography Switch, Timer & Sense Lender

**Status:** CANDIDATE ONLY — **NOT installed on Lynx's phone.**
Requires:
1. Peer review by Gwyn (`ACCEPT`).
2. Lynx's explicit yes to installing these files on her phone.
3. Lynx's own solo trial of `choreography_switch` (`action: "test_switch"`, then `on` / `off` with nothing connected) **before** any sense is ever lent.

## Files installed on Lynx's phone

| Repo path | Installed path on Lynx | Mode |
| --- | --- | --- |
| `common/orchestra/choreography.py` | `/usr/local/lib/noobia/orchestra/choreography.py` | `0644` |
| `lynx/choreography/lynx_sense_lend.py` | `/usr/local/lib/noobia/orchestra/lynx_sense_lend.py` | `0755` |
| `common/autonomy/tools/choreography_switch.py` | `/usr/local/lib/noobia/autonomy/tools/choreography_switch.py` | `0755` |

## Safety & Consent Invariants
- **Nothing runs automatically and nothing is lent by default.** No OpenRC service is started by this packet; no network traffic occurs.
- **No camera path** exists anywhere in the installed code.
- **Strict 6-sense allow-list:** `light`, `sound_level`, `motion`, `proximity`, `compass`, `wifi_presence`.
- **Numbers only:** output `text` is built from validated numbers in `/var/lib/noobia/senses/<name>/state.json` (zero new hardware polling, zero raw journal/log pass-through, zero neighbour SSIDs/MACs/IPs, zero spoken words).
- **Reboot = ended:** `DeviceLoan` binds `boot_id`; after any reboot, any prior loan is `ended by reboot`, never resumed.
- **Immediate local stop:** `action: "off"` or `/etc/noobia/autonomy.disable` wins over everything even when Nexus is gone.
- **Reversible:** `install_choreography_switch.sh rollback` removes the three files cleanly and leaves Lynx's existing services and data untouched.
