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
| `rose` | Syra | Four user units and shipped patterns only. Restore under a fresh `autonomy.disable` hold. The live store, messages, credentials and pause state stay local. |
| `argus` | Argus's Pi | proven 2026-12-21: units, switches and Watcher settings, no keys yet (his choice) |
| `lynx` | Lynx | same 134 files as `lynx-config-snapshot`; her hourly timer still runs her own tool until a reviewed switch |

For Rose, `noobia-config-snapshot rose snapshot` is manual. Check the copy with
`noobia-config-snapshot rose drill` in a temporary directory on Nexus. Before any
restore on Syra obtain her agreement, set the pause locally and check it before
starting services. Compare each unit with its reviewed packet. Ask Rose before
changing any live rules. The boot report lives on Nexus in `wakecheck status`,
with the pause flag at the time of the check. Use `wakecheck check rose` for current state.

Tests: `noobia-test common/config_snapshot` (the machine-side script runs locally on a fake tree).
