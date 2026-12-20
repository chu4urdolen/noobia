# noobia-config-snapshot

Versioned copies of a Noob machine's live configuration, kept privately on Nexus. Linux-generic
(PLACEMENT.md C13), grown from Lynx's `lynx-config-snapshot` (NA-70).

    noobia-config-snapshot argus snapshot   # keep a copy only if something changed
    noobia-config-snapshot argus diff       # what changed on the machine since (hashes only)
    noobia-config-snapshot argus drill      # restore the latest into a throwaway folder and verify
    noobia-config-snapshot argus list

Each machine is one profile in [`profiles/`](profiles/): how to reach it (`ssh`, `port`,
`ssh_options` for a pinned host key), its init system (`openrc` runlevels or `systemd` enabled
units), named `dirs` (one level deep, never recursive), `files`, `globs`, `sqlite` databases
(copied with SQLite's backup API, read-only), `essentials` a restore cannot do without, and the
private `store` (Git-ignored, mode 700, files 600). File contents are never printed.

| Profile | Machine | State |
| --- | --- | --- |
| `argus` | Argus's Pi | proven 2026-12-21: units, switches and Watcher settings, no keys yet (his choice) |
| `lynx` | Lynx | same 134 files as `lynx-config-snapshot`; her hourly timer still runs her own tool until a reviewed switch |

Tests: `noobia-test common/config_snapshot` (the machine-side script runs locally on a fake tree).
