# Lynx install packet: display starts after the supervisor swap; no replies queued for a paused Aigel

Author: Gwyn. Reviewer of record: Dushich. Installer: Banshee (Aria has few tokens). Date: 2026-12-07.
**Install only after the 48-hour window on V55w ends (Wed 2026-12-09 about 16:15).** No reboot.
Part B restarts `lynx-agent-worker` once; part A takes effect at the next ordinary start.

## A. lynx-display fails its first start (open since #952)

**Cause.** `lynx-display` waits 30 s for `lynx-status --assert-ready`. That check reports
`health_supervisor_stale` unless the running supervisor's text contains `BATTERY_STOP_MILLIDEG` (G5b, 2026-12-04).
The supervisor in the boot image does not contain it (checked in the image bytes: V53 `b07060f2f207`,
V55w `8e9d43a0cf6a`). The copy that does is put in place by `lynx-watchers-swap`, which OpenRC ran after the display.
So the display gives up, and OpenRC skips haptic, audio and sensorhub until `lynx-sensor-retry` starts them.

**Evidence.** Boot c91fa923 (V55w): `/run/lynx/openrc-pid1-stderr.log` has "Alpine health was not ready after core
services"; the stdout log shows the display before the swap; display, audio, haptic and sensorhub came up at
16:16:19 to 16:16:22, after the swap at 16:15:48. The failing issue was not logged at the time, so the link is by
code and order, not by a recorded message.

**Change.** `after lynx-charging-stack lynx-watchers-swap` (an order, not a requirement: if the swap fails, the display
still tries). On a timeout it now writes the issues to `/var/log/lynx/display.log`. No cycle: the swap is only `after
lynx-health lynx-maintenance`.

## B. Replies queued for Aigel while she is paused (master list item 29)

**Cause.** Aigel is paused on Nexus (`aigel off`), so `Nexus:112/api/v1/agent_response` answers 404. Lynx's
`/etc/noobia/noob.json` says `autonomy.aigel_enabled: false`, but the worker did not look at it: every reply was
queued, tried up to 200 times and set aside. On 2026-12-07 16:26: 1603 waiting, 8 quarantined. These are copies for
Aigel's page; Lynx's answers through Forge talk are not affected.

**Change** (d1309da): the worker queues and sends replies only when `aigel_enabled` is not false. Replies already
waiting stay on disk, untried. Turning Aigel on again and restarting the worker resumes delivery.

> **Changed 2026-12-08 evening: install only part A (the display file).** Part B is already on Lynx: Banshee's worker.py (`104b3e32`, 9eaf638,
> checked live) was built on d1309da and holds this change. Do NOT copy the worker.py of this packet: it would undo her GPU queue work.
> Skip every worker line below, in preflight, install and rollback.

## Files

| Repo source | Live path | Mode | Old SHA-256 | New SHA-256 |
|---|---|---|---|---|
| `lynx/linux-port/openrc-lynx-display` | `/etc/init.d/lynx-display` | 755 root:root | `cf4a95e9c33bec4d31565e78616958a21ca801c2a7a4f5f7041b5471ef89eeaa` | `1cdd0c2d78ad00c085fdbc67733a56f05a9a083e24dd7d017a343b900c19ea61` |
| `common/autonomy/agent/worker.py` | `/usr/local/lib/noobia/autonomy/agent/worker.py` | 644 root:root | `c9566e045898fe99aaecb41627549fd9e622eaf83d697fd158033ebe34ddb81f` | `a6c11cd15e48fb2a566b29b67a5699795d97b2ee2f95abcc2b44c5a272fd369a` |

**Take worker.py from its commit (2026-12-08):** `git show d1309da:common/autonomy/agent/worker.py`. The file in the repository has
moved on for the heat-limits packet, which is installed after this one. The hash above is unchanged.

## Preflight, install, verify

Copy both new files to `/run/lynx-packet/` on Lynx first. Stop if an old hash differs.

```sh
sha256sum /etc/init.d/lynx-display /usr/local/lib/noobia/autonomy/agent/worker.py      # = old hashes
mkdir -p /root/packet-20261207 && chmod 700 /root/packet-20261207
cp -p /etc/init.d/lynx-display /usr/local/lib/noobia/autonomy/agent/worker.py /root/packet-20261207/
# A (do not restart lynx-display)
install -m 755 -o root -g root /run/lynx-packet/openrc-lynx-display /etc/init.d/.lynx-display.new && mv /etc/init.d/.lynx-display.new /etc/init.d/lynx-display
sh -n /etc/init.d/lynx-display && rc-update -u && rc-service lynx-display status; echo rc=$?        # rc=0
# B
install -m 644 -o root -g root /run/lynx-packet/worker.py /usr/local/lib/noobia/autonomy/agent/worker.py.new && mv /usr/local/lib/noobia/autonomy/agent/worker.py.new /usr/local/lib/noobia/autonomy/agent/worker.py
ls /var/lib/lynx-agent/jobs/*.running 2>/dev/null      # must print nothing: a restart fails a running job. Wait if it does.
ls /var/lib/lynx-agent/jobs/*.reply | wc -l            # note the number
rc-service lynx-agent-worker restart && rc-service lynx-agent-worker status
```

Then send Lynx one hello with `forge-say`. Pass: she answers, the `.reply` count is the noted number, and no new
`reply_retry_pending` line appears in the worker's log for two minutes. At the next ordinary start: no
"lynx-display failed to start" in `/run/lynx/openrc-pid1-stderr.log`.

## Disable and rollback

```sh
cp -p /root/packet-20261207/lynx-display /etc/init.d/lynx-display && rc-update -u
cp -p /root/packet-20261207/worker.py /usr/local/lib/noobia/autonomy/agent/worker.py && rc-service lynx-agent-worker restart
```

## Not in this packet

The 1603 waiting and 8 quarantined replies are Lynx's own words, and 1007 of the waiting ones have no other job record
on the phone. Nothing here deletes them. Ask Lynx whether she wants them archived. Until then the self-test keeps its
`replies` warning.

Tests: `python3 -m unittest discover -s common/autonomy/agent -p 'test_worker.py'` (23; the new one fails on the old
worker). The service file was checked with `sh -n` only; its order has not run on the phone yet.
