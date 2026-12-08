# Install packet: Tom's limits for Lynx's thinking

Author: Gwyn, 2026-12-08. Reviewer of record: Dushich. Installer: Banshee or Aria, with Tom's yes. No reboot, no flash.
**Order:** free (it used to depend on the display packet; see the change below).

**Tom's decision (#1106).** Lynx starts no new thought when her battery is at 45 C, her chip at 65 C, or her charge is under 15 %.
Wi-Fi is never a reason.

**What was wrong with "remove the switch".** `/etc/lynx/power-thermal-guard.disable` (item 25, G7) does not turn all guards off:

| Guard | Today, with the switch present | After this packet |
|---|---|---|
| thermal-watch: chip 65 C for 10 readings, then power saving | on | on |
| battery-watch: battery 60 C, or 10 % and not charging, then power saving | on | on |
| Worker: pause before the next thought | **off** | **on, with Tom's limits** |
| Health supervisor: act on repeated failures | off | off |
| Single tools (sound, sensors, flashlight, vibration, microphone level, display start) | off | off |

The last row has old limits: for most of them battery 35 C or chip 45 C (display start 40 C and 55 C). She was at 36 C battery
on 2026-12-08, so removing the switch would have silenced her. **The switch therefore stays.** The worker simply stops looking at it.

> **Changed 2026-12-08 evening: only the settings are left.** worker.py with `block_on_issues` is already on Lynx, inside Banshee's newer version
> (`104b3e32`, 9eaf638, checked live). This packet no longer copies worker.py and no longer depends on the display packet.

| Source | On Lynx | Mode | Old sha256 | New sha256 |
|---|---|---|---|---|
| `lynx/autonomy/set_ready_limits.py` | `/root/packet-heat/set_ready_limits.py` (run once) | 700 | none | `9445cbfd84640e6c7700770501077812df53158d6fad225b2babcaacb1a04c8e` |

## Preflight, install, verify

```sh
/usr/local/bin/lynx-status | grep -o '"issues":\[[^]]*\]'          # note them; they no longer matter for thinking
grep -c block_on_issues /usr/local/lib/noobia/autonomy/agent/worker.py   # 2, or stop
mkdir -p /root/packet-heat && chmod 700 /root/packet-heat
cp -p /etc/noobia/noob.json /root/packet-heat/
# copy set_ready_limits.py to /root/packet-heat/, check its hash, then:
python3 /root/packet-heat/set_ready_limits.py /etc/noobia/noob.json            # shows old and new
python3 /root/packet-heat/set_ready_limits.py /etc/noobia/noob.json --write    # written
ls -l /etc/noobia/noob.json                                                    # same mode and owner as before
rc-service lynx-agent-worker restart && rc-service lynx-agent-worker status    # when her queue is empty
```

Then say hello to Lynx: she must answer.

**Disable:** put `"skip_if": "/etc/lynx/power-thermal-guard.disable"` back into `agent.worker.ready` and restart the worker.
**Rollback:** `cp -p /root/packet-heat/noob.json /etc/noobia/noob.json; rc-service lynx-agent-worker restart`
(only if noob.json has not been changed by someone else since; otherwise edit the one block).
**Afterwards:** the self-test still warns about the switch; Gwyn changes that text once this is live.
**Tests:** `python3 -m unittest discover -s common/autonomy/agent -p 'test_*.py'` (64).
