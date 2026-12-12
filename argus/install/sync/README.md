# Pinned packet staging on Argus's Pi

`pinned-sync` validates and stages exact packet files without changing a live
service. The command reads a JSON manifest with a packet name and files under
`common/` or `argus/`:

```json
{
  "packet": "watcher-1.1",
  "files": [
    {"path": "common/autonomy/senses/capture_gap.py", "sha256": "<64 lowercase hex digits>", "mode": "0644"}
  ]
}
```

Generate hashes with `sha256sum` and modes with `stat -c %a`; the manifest is
part of the reviewed install packet. Run `pinned-sync MANIFEST.json` to check
local files, then `pinned-sync MANIFEST.json --apply` to stage on Argus's Pi.
The output names the content-addressed staging directory under
`/noobia/argus/data/install-staging/`. It puts the manifest at
`STAGE/manifest.json` and verifies that file's hash along with every listed
file's hash and mode on the Pi. Pass that staged manifest to `packet-apply`.
A packet's own install step must recheck the staged hashes and modes, inspect
preflight state, install the files, and verify or roll back the live service.
The staging command never deletes destination files or enables a unit.

## Debian/systemd harness gate

`argus/install/harness/argus-autonomyd.service` is a source unit, not yet
installed. It runs `autonomyd.py` as `argus` with `NOOB_CONFIG` pointing to
`/noobia/argus/noob.json` and logs to journald. It currently grants no
`ReadWritePaths`: the v2 profile and host-specific adapter do not yet exist,
so its actual state directories are unknown. Before proposing the unit,
identify every write path from that profile, create only those state
directories, and add exact directory paths to `ReadWritePaths`. Never grant
all of `/noobia/argus/data`, which would include Argus's databases. First
run the unit's `ExecStartPre` command on the Pi as `argus`; it must report
`ok: true` and `host: argus`. Then inspect its effective write paths and
dependencies against the actual profile.
Only after Argus sees the packet and a peer reviews it: stage by manifest,
recheck remote hashes/modes, install source unit mode 0644 into
`/etc/systemd/system`, `systemctl daemon-reload`, `systemctl enable --now`,
and verify `systemctl is-active` plus journal and view state. `systemctl
disable --now argus-autonomyd.service` is the disable switch; restore the
previous unit or remove this unit and reload for rollback. Never erase state.

Sensekit is a library loaded by each sense entry script. Individual senses
run as separate bounded systemd units and timers, as packet 1.1's capture-gap
unit shows. Each packet names its own writable state and uses `NoNewPrivileges`,
`ProtectSystem`, and a packet-specific disable/rollback. This avoids starting
an unfinished shared sense loop as a persistent daemon.
