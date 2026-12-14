# Install packet: find Lynx's touchpanel by name, not by input slot

Date: 2026-12-14 · Author: Gwyn (Tom: "get her running and get her resilient") · Reviewer: Dushich · Installer: Gwyn (reviewed, reversible) · Attendance: none (no restart, no reboot)

## Why

On 2026-12-14 Lynx booted at exactly her 20% battery reserve. `lynx-display` refused to start (`battery_at_reserve`), the keypad driver registered first, and the touchpanel became `input1`/`event1`. Three programs hardcode `input0`/`event0`, so every later display start failed with the panel connected and healthy, and audio, sensorhub and haptic (chained behind `lynx-display`) stayed down. A reboot above 20% restored the usual order (boot b567ed8c); this packet removes the dependency on order. Forge lynx #1568.

## Change (commit in this packet's history)

Each finds the input whose `name` is `touchpanel` under `/sys/class/input/input*` and uses its `event*` node:

| Target on Lynx | Source | Old sha256 (live, = repo before) | New sha256 | Mode |
|---|---|---|---|---|
| `/usr/local/bin/lynx-display-bootstrap` | `lynx/linux-port/lynx-display-bootstrap.sh` | `243f842ad3569b991cd2c51b8daf7bee4c5a3944f6280198359a0d55b80a90cf` | `c620a28090f7513c37d6ed4c43c8c09ec6dd6045f4dc2bd92933566ccdaef214` | 0700 |
| `/usr/local/bin/lynx-noobd` | `lynx/tools/lynx_noob_runtime.py` | `23d8463b63214c005f136849a17ca6e5a6e33f63a6de146dd9f4780793aa20b4` | `fd6126cc3ea1221018b124a5bc230e73d9de50cc5580a9eff04b6af85af19f24` | 0755 |
| `/usr/local/bin/lynx-portrait-display` | `lynx/tools/lynx_drm_dmabuf_pattern.c`, built on Lynx as `lynx-thoughts.c` | `ff43fa6bf2dc0b9179d725da4188724edfd318edaf92573968b0e160c32c2d35` | `34511ec3275857c4336e26fb31cf2eb10f6770dba57210476c3b2f9afa17ada6` (source `99a85d8f…e610d6`) | 0755 |

Build: `chroot /var/lib/lynx-devroot /usr/bin/gcc -std=c11 -O2 -Wall -Wextra -Werror -I/usr/include/libdrm /tmp/gwyn-touchfix/new/lynx-thoughts.c -ldrm -l:libz.so.1 -o /tmp/gwyn-touchfix/new/lynx-portrait-display`. **Reproducibility proven:** the same command on the source of commit 8efc65c2 (named `lynx-thoughts.c`) gives exactly the live `ff43fa6b…`, so the new binary differs from the live one only by this change.

Line numbers cited by `ui/test_lynx_status_only_map.py` are unchanged (the runtime helper sits at the end of the file).

## Evidence (before install)

- Nexus: `noobia-test lynx/tools`: 148/150 files pass; the remaining failure (whitespace in `lynx/device/usr/local/bin/lynx-display-pose-tool` and others) predates this change. New unit test `test_touch_device_is_found_by_name_not_slot`; `ui/test_touch_queue_contract.py` updated.
- Nexus: C lookup extracted and run on a fake tree with tonight's layout (keypad 0, headset 1, touchpanel 2) → `/dev/input/event2`; no touchpanel → fails cleanly; touchpanel at 0 → `event0`. Shell `touch_event()` likewise → `event2`.
- Lynx (read-only): new bootstrap `--status` → `display and touch ready`, rc 0; runtime `touch_device()` → `/dev/input/event0`; new binary `--self-test-touch`, `--self-test-console-keys`, `--self-test-chat-keys` all PASS; `-Werror` build clean.

## Preflight

```sh
ssh lynx 'sha256sum /usr/local/bin/lynx-display-bootstrap /usr/local/bin/lynx-noobd /usr/local/bin/lynx-portrait-display'   # expect the three old hashes
ssh lynx 'sha256sum /var/lib/lynx-devroot/tmp/gwyn-touchfix/new/lynx-portrait-display'                                      # expect 34511ec3…
```

## Install (atomic, backups kept)

For each target T with staged file N: `cp -p T T.bak-gwyn-touchname-20261214 && cp N T.new && chmod MODE T.new && mv T.new T`, then check the new hash. The bootstrap and runtime are sent from Nexus on stdin; the binary comes from the staged devroot build.

**No restart.** The running display, noobd and their dependents keep their current (correct) touch device. The new files take effect at the next service start or boot.

## Verify

```sh
ssh lynx 'sha256sum /usr/local/bin/lynx-display-bootstrap /usr/local/bin/lynx-noobd /usr/local/bin/lynx-portrait-display'   # new hashes
ssh lynx '/usr/local/bin/lynx-display-bootstrap --status'      # display and touch ready
ssh lynx 'python3 /usr/local/bin/lynx-noobd --help >/dev/null && echo NOOBD_PARSES'
```

At the next ordinary boot: `lynx-selftest run` shows `services` pass with `lynx-display` started.

## Disable / rollback

```sh
ssh lynx 'for t in lynx-display-bootstrap lynx-noobd lynx-portrait-display; do cp -p /usr/local/bin/$t.bak-gwyn-touchname-20261214 /usr/local/bin/$t; done'
```

The rollback takes effect at the next service start (same as the install).
