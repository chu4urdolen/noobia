# Lynx install packet: haptic helper waits for noobd (reflex failures)

Author: Gwyn. Reviewer of record: Dushich. Installer: Aria. Date: 2026-12-05.
No restart, no reboot. Attendance: none. Evidence: forge #943.

## Why

Her two reflexes ('touch.*hold', 'shake|rock') run `/usr/local/bin/lynx-agent-haptic pulse`.
4 of 7 runs failed, all while she was handled around a boot or shutdown, when noobd's socket
was missing ('No such file') or the haptic driver answered before it was ready ('haptic NRP
call failed'). Last night's failure was Tom rocking her to sleep (her events 02:55:07/02:55:09).

## Change

`ready_status()`: the first, idempotent HAPTIC_STATUS read is retried every 0.25 s for up to
5 s. The pulse command itself is never retried, so she can never buzz twice; stop and the
after-check are unchanged. Power/thermal check unchanged.

| Repo source | Live path | Mode | SHA-256 |
|---|---|---|---|
| `lynx/tools/lynx_agent_haptic.py` | `/usr/local/bin/lynx-agent-haptic` | 755 root:root | `ca92472b8433ab27e64c36e659b605e807a40d18a0c285c4e86290da89d5b76a` |

## Preflight / install / verify / rollback

```sh
sha256sum /usr/local/bin/lynx-agent-haptic   # expect 05f9344a00cc5a9bfa9ec0e4c0eb6d59b5ac33de4774c33c52268283679f16c8 (= repo before this change)
cp -p /usr/local/bin/lynx-agent-haptic /var/lib/noobia/lynx-agent-haptic.bak-20261205
install -m 755 -o root -g root lynx_agent_haptic.py /usr/local/bin/lynx-agent-haptic.new && mv /usr/local/bin/lynx-agent-haptic.new /usr/local/bin/lynx-agent-haptic
sha256sum /usr/local/bin/lynx-agent-haptic   # = table
echo '{}' | /usr/local/bin/lynx-agent-haptic status   # {"ok":true,"active":false}
# rollback: cp -p /var/lib/noobia/lynx-agent-haptic.bak-20261205 /usr/local/bin/lynx-agent-haptic
```

The status check is the only live probe; it does not buzz. The next touch-hold or rocking
exercises the pulse path; reflex_executions should show exit 0.

Tests: `cd lynx/tools && python3 -m unittest test_lynx_agent_haptic` (4, incl. waits-then-pulses-once
and gives-up-without-pulsing). Self-test (Nexus only, live on commit): reflexes now judged on the
last 24 h, not all-time totals.
