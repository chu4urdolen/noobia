# Iris Nexus autonomy install packet

Scope: two user `aria` oneshot services and timers on Nexus. Installer: Aria.
This packet leaves the ESP32 firmware, Neo services and active VM untouched.
The worker may choose one bounded status, mic level, or LED action for an ESP
detector event. The local stop file blocks it, and every result returns to the
senses DB. Noob waived a second reviewer for this task on 2026-11-29; Dushich
reviews this packet and the code before enablement.

| Payload | Installed path | Mode | SHA-256 |
| --- | --- | --- | --- |
| `pump.py` | `/noobia/iris/autonomy/pump.py` | 0644 | `b3e9bc6804b13141c7ba1435dc48e8159b6fa8ddfe9ac523022e4e112403f5ad` |
| `normalize.py` | `/noobia/iris/autonomy/normalize.py` | 0644 | `9975c597cae99f882508c28fdd0045a2f307fc5ebb71bb0a30edc207e755e5f3` |
| `worker.py` | `/noobia/iris/autonomy/worker.py` | 0644 | `ab643007b2b70dd0e4f3c9fb0df37ebe487fa5fa2f1eee7972d1500bb5b9e138` |
| `actions.py` | `/noobia/iris/autonomy/actions.py` | 0644 | `171e3b7e89d22177354dc9a4da31eb69b6d7a13790e03c4ea34450afe4d842d9` |
| `decision.py` | `/noobia/iris/autonomy/decision.py` | 0644 | `0349b60a419771f8c99987d48e6c8f6577fad7fb66eb3d3674fff4c66b145a78` |
| `memory.py` | `/noobia/iris/autonomy/memory.py` | 0644 | `5f5a13ec914d017eb911d655a635620d91da153a94c16cccb691c79975d63071` |
| `iris-autonomy-pump.service` | `/etc/systemd/system/iris-autonomy-pump.service` | 0644 | `8e1408c7db6268ada1d8ee5355229945ac13e63711bb90d5c8b60722d1baa08b` |
| `iris-autonomy-pump.timer` | `/etc/systemd/system/iris-autonomy-pump.timer` | 0644 | `1b2311e524d6a52005d632f54000ba700687500fce236df7e81f8af7ed967914` |
| `iris-autonomy-worker.service` | `/etc/systemd/system/iris-autonomy-worker.service` | 0644 | `84cddaffe27990c38e2a11f874ee8e226d719152dd55665b41fc16ec8892520e` |
| `iris-autonomy-worker.timer` | `/etc/systemd/system/iris-autonomy-worker.timer` | 0644 | `3d6bf3e99328d370a0ecc7b7c43d499bbf70a36abe018a2c60469e20914e06f1` |

State stays in ignored `/noobia/iris/private/`: `senses.sqlite3` with raw
observations and processing markers, and `autonomy/jobs` plus
`autonomy/responses.sqlite3`. Back up state before removal or rollback.

## Preflight

1. Verify the ten hashes, `systemd-analyze verify` on the four unit sources,
   and `python3 -m unittest discover -s iris/autonomy -p 'test_*.py' -q`.
2. Confirm `iris-senses-sync.timer` active, `python3 iris/senses/relay.py status`
   healthy, and the inference proxy `/health` returns `ok`.
3. Confirm `iris/private` is mode 0700 and the key file is readable by `aria`.
   Never print the key. Confirm Dushich PASS on replay, queue recovery, model
   action bounds, feedback loop guard, and semantic memory startup.
4. Record the pending and done job counts and active VM status.

## Install and verify

Run from `/noobia` after the review:

```sh
sudo -n install -m 0644 iris/autonomy/iris-autonomy-pump.service /etc/systemd/system/
sudo -n install -m 0644 iris/autonomy/iris-autonomy-pump.timer /etc/systemd/system/
sudo -n install -m 0644 iris/autonomy/iris-autonomy-worker.service /etc/systemd/system/
sudo -n install -m 0644 iris/autonomy/iris-autonomy-worker.timer /etc/systemd/system/
sudo -n systemctl daemon-reload
sudo -n systemctl enable --now iris-autonomy-pump.timer iris-autonomy-worker.timer
```

`systemctl is-active` must return `active` for both timers. Run each service
once, inspect their bounded JSON output in the journal, and check that every
`processing.state=queued` event has one durable job ID. The worker must move
a job to `.done` only after a response row exists; inference errors leave it
pending for retry. The Neo collector and ESP32 VM must remain responsive.

## Disable and rollback

`sudo -n systemctl disable --now iris-autonomy-pump.timer
iris-autonomy-worker.timer` stops new processing. Wait for active oneshot
services to finish or stop only those two units. To roll back service files,
restore the prior copies if any, or remove only these four newly installed
units and reload systemd. Keep the SQLite and job state for recovery; never
delete pending jobs as part of rollback. A local stop file at
`/noobia/iris/private/autonomy/disable` blocks new adapter delivery while
preserving relay events for later replay.

Attendance: Aria at installation. No physical action is needed.
