# Iris senses relay (IRIS-01/02/03 groundwork)

`relay.py` is a small standard-library daemon for Neo. `collect --journal` keeps a TCP
connection to Iris's **USB-only** NRP/1 port and durably stores asynchronous
`NRP/1 0 EVENT ...` lines with UUID, UTC capture time, source, kind and raw
text. It records link transitions and Iris-related Neo service/kernel journal
entries with a durable cursor. Unrelated journal messages are skipped.
A one-shot `irisctl-usb` command takes over
the ESP server's single client slot; the collector reconnects afterwards.
Neither board is restarted on a link failure.

Nexus runs `sync` to pull batches through its existing authenticated, pinned
SSH connection to Neo. It commits each batch to its own SQLite DB, then sends
an acknowledgement. A lost acknowledgement replays the same IDs and is
deduplicated. The Neo database is retained; acknowledgement marks rows rather
than deleting them. No new network listener or key is installed.

## Commands

On Neo:

```sh
python3 /home/noob/iris-senses-relay.py collect --journal
python3 /home/noob/iris-senses-relay.py status
python3 /home/noob/iris-senses-relay.py export --limit 10
```

On Nexus:

```sh
python3 /noobia/iris/senses/relay.py sync
python3 /noobia/iris/senses/relay.py status
```

`--db` overrides the database path for tests and maintenance. The installed
Neo `@reboot` entry runs `iris-senses-watch.sh` with a singleton lock and
bounded restart delays; Nexus runs `iris-senses-sync.timer` every 10 seconds.
See `INSTALL.md` for hashes, status, disable and rollback commands. Dushich
reviewed the relay and boot wrapper. Noob waived the second reviewer for this
task on 2026-11-29.

## Limits and next wiring

The ESP runtime sends events only to connected transports; it does not offer
replay. Events generated during a USB outage or the short handoff to a command
client can be lost before Neo sees them. `LINK_DOWN`/`LINK_UP` records expose
the gap, but cannot reconstruct those events. Continuous capture while other
USB command clients are active needs a multiplexing gateway or an ESP event
buffer. The current relay captures ESP events, Neo journal, and link state;
hardware telemetry, image/audio references, and disk quota alarms remain open.
The Nexus relay-to-agent pump is implemented and has queued one real ESP
microphone detector event. Its periodic service and the inference worker still
need live verification.
The live VM and BLE route are left intact.

The installed Neo boot path needs a post-reboot check; we did not reboot Neo
to test it.
