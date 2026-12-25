# Syra power from Nexus

**Keep the plug connected.** Tom and Rose agreed in principle to a cut after a
deliberately requested, verified shutdown. Calibration, review and an attended
test with Rose's consent and Tom present are pending. The timer has been retired and
the protected relay rejects OFF and toggle. If Syra is halted with power
connected, she may need the local power button.

## Leave Syra asleep

On Nexus, record who requested the hold and why. This is a local policy change
that works even with the plug offline. It sends nothing to Syra.

```sh
/noobia/aria/syra-power asleep --by Rose --why 'Let me sleep until I ask'
/noobia/aria/syra-power status
```

The hold survives Nexus reboots, cancellation and old timers. Only a deliberate
`syra-power on` with confirmed power releases it. This also clears the legacy
`private/syra-wake-off` marker. `syra-start`, `start-plug` and protected `plug on`
are aliases for that deliberate decision. A failed ON keeps the hold.
`cancel` withdraws a wake opportunity. An OS shutdown already accepted by SSH
will still proceed.

## Power, boot and Rose's session

Applying mains can itself boot the Pi. Confirm that boot is wanted before
deliberate ON and verify the actual power-return behaviour before commissioning
automatic wake. An already powered Pi gets no cycle. Inspect it locally.
The controller never contacts an agent, starts a session or changes
`autonomy.disable`. Rose wants Tom there for her first local session.

## Explicit OS shutdown

`syra-shutdown` and `stop-plug` require a named requester and a kind.
Example for inspecting the syntax only:

```sh
/noobia/aria/syra-power shutdown --kind goodnight --by Rose --dry-run
```

Kinds are `goodnight`, `sleep`, `maintenance` and `safety`. Tom or a maintainer
can request an emergency stop immediately, without waiting for consent.
Use `--kind safety` and the requester's name. All stops require deliberate action.
The controller revokes old wake permission before using SSH with strict
host-key checking. A sleep hold preserves its requester and reason through
any shutdown, including emergency stops. The controller records the latest
shutdown inside the hold. It never waits on the plug for an OS stop.
SSH acceptance records `unverified`. A failure records `failed`. Both leave
the relay state unknown and block future wake. SSH acceptance, elapsed time,
low consumption alone and network silence cannot establish a completed halt. A stale `_cut` invocation is inert.

## Measure the next ordinary goodnight

On Nexus, read once while Syra is known to be running. For the next planned
shutdown, run the second command in a separate terminal and wait for
`Armed trace` before the coordinator issues the usual goodnight. Both
commands only read the plug. Neither contacts Syra or changes the power record.

```sh
/noobia/aria/.venv/bin/python /noobia/aria/syra_meter.py read
timeout 510s /noobia/aria/.venv/bin/python /noobia/aria/syra_meter.py watch
```

Allow about 20 seconds of awake readings. The watcher waits up to five minutes
for a new named goodnight on this Nexus boot, including one inside a sleep
hold. It samples every two seconds until three minutes after it sees the
controller's SSH acceptance. Keep Nexus up for that window. The trace is
private (`aria/private/syra-meter/*.jsonl`, mode 0600). A timeout, error,
or changed request leaves an incomplete observation. Continue checking the
actual shutdown separately.

Each row has wall time and elapsed seconds from arming. `requested_at` is the
controller's request time. `ssh_accept_seen` marks when the watcher first saw
acceptance, which can lag during a meter read. Compare sample times and
durations for gaps. `on` comes from status just after refreshing DPS 21
(likely mA), 22 (likely tenths of a watt) and 23 (likely tenths of a volt).
Keep the raw values. The plug sometimes reports only changes. `refreshed`
lists the fields returned by the refresh. Other values come from the status
snapshot and may be stale. Even a refresh cannot guarantee when the meter
sampled the load. Missing readings are gaps, never zeroes.

Tom should record the time and independent local evidence of a finished
halt, plus any restart or fault. Compare that with the awake baseline,
transition and final readings. Keep mains connected throughout. A flat trace
can also mean a fault. It grants no wake or cut permission.

Before implementing a cut, review a separate positive halt signal with Gwyn
and Rose. It must identify this boot of Syra and this deliberate goodnight,
exclude an interrupted shutdown, and still be valid at the time of the cut.
Recheck for cancellation, sleep holds and a changed plug. On uncertainty,
leave power connected and alert Tom. Only a confirmed single cut could
complete a goodnight for the next Nexus boot. Keep automatic wake held until
the supervised power-return test and review.

## Recovery and reports

Run `syra-power status` on Nexus to read the private record. The controller
writes it atomically under a file lock in `aria/private/syra-power.json`.
Keep the reason free of secrets. Relay credentials live only in
`aria/private/smartplug.json` (0600). The local key is configured on Nexus.
Routine wake skips print their reasons to stdout. On uncertainty the CLI
writes a message for Tom to stderr
(the journal under systemd) and tries a critical Nexus desktop notification.
Desktop delivery depends on a logged-in session. Check Syra locally before
retrying any uncertain operation. See [the boot packet](WAKE-PACKET.md).

Syra's scoped sudoers rule is `/etc/sudoers.d/noobia-rose-poweroff`.
The original backup is under `/var/backups/noobia-rose-agent-20261006-232428/`.
