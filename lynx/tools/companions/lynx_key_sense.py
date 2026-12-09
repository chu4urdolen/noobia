#!/usr/bin/env python3
"""Lynx's Volume Down key as a sense (2026-12-09, Gwyn; the key itself is Item 13, mtk-kpd).

Reads the mtk-kpd input device (found by name in /proc/bus/input/devices,
event2 today) and writes one sense line per press:

    NOOBIA P1 body key.press key=volume_down hold_ms=180 | Someone pressed your Volume Down key.
    NOOBIA P1 body key.hold  key=volume_down hold_ms=2100 | Someone held your Volume Down key for 2.1 s.

A hold is a press of at least HOLD_MS. Her wink (lynx-wink) is a reflex on
key.press, so it answers at once, without a thought; the line also reaches her.
Bounded: at most MAX_PER_MIN lines a minute (extra presses are counted into
the next line, never lost silently). Without the device it waits quietly
(one check a minute); it never grabs the device, so nothing else is affected.
Disable: touch /etc/lynx/key-sense.disable (checked at every start and every minute).
"""

import os
from pathlib import Path
import struct
import sys
import time

sys.path.insert(0, os.environ.get("LYNX_SENSES_COMMON", "/usr/local/lib/noobia/senses/common"))

EVENT = struct.Struct("llHHi")            # struct input_event on 64-bit Linux: 24 bytes
EV_KEY, KEY_VOLUMEDOWN = 1, 114
HOLD_MS = 1500
MAX_PER_MIN = 12
DEVICE_NAME = "mtk-kpd"
PROC_INPUT = os.environ.get("LYNX_PROC_INPUT", "/proc/bus/input/devices")
DISABLE = Path(os.environ.get("LYNX_KEY_SENSE_DISABLE", "/etc/lynx/key-sense.disable"))


def find_device(proc_input: str = PROC_INPUT) -> str | None:
    try:
        blocks = Path(proc_input).read_text(errors="replace").split("\n\n")
    except OSError:
        return None
    for block in blocks:
        if f'Name="{DEVICE_NAME}"' in block:
            for line in block.splitlines():
                if line.startswith("H: Handlers="):
                    for h in line.split("=", 1)[1].split():
                        if h.startswith("event"):
                            return f"/dev/input/{h}"
    return None


class Presses:
    """Turns key down/up into lines, with the per-minute bound."""

    def __init__(self, emit, clock=time.monotonic):
        self.emit, self.clock = emit, clock
        self.down_at = None
        self.window_start, self.sent, self.missed = clock(), 0, 0

    def key(self, value: int) -> None:
        now = self.clock()
        if value == 1:
            self.down_at = now
        elif value == 0 and self.down_at is not None:
            hold_ms = int((now - self.down_at) * 1000)
            self.down_at = None
            if now - self.window_start >= 60:
                self.window_start, self.sent = now, 0
            if self.sent >= MAX_PER_MIN:
                self.missed += 1
                return
            self.sent += 1
            fields = {"key": "volume_down", "hold_ms": hold_ms}
            extra = ""
            if self.missed:
                fields["missed"] = self.missed
                extra = f" ({self.missed} quick presses before this were only counted)"
                self.missed = 0
            if hold_ms >= HOLD_MS:
                self.emit("key.hold", fields, f"Someone held your Volume Down key for {hold_ms / 1000:.1f} s.{extra}")
            else:
                self.emit("key.press", fields, f"Someone pressed your Volume Down key.{extra}")


def sense_emit(event, fields, text):
    from lynx_senses_lib import emit_line, import_sense
    emit_line(import_sense(), 1, "body", event, fields=fields, text=text)


def read_events(path: str, presses: Presses) -> None:
    with open(path, "rb", buffering=0) as dev:
        while not DISABLE.exists():
            data = dev.read(EVENT.size * 16)
            if not data:
                return
            for off in range(0, len(data) - EVENT.size + 1, EVENT.size):
                _s, _us, etype, code, value = EVENT.unpack_from(data, off)
                if etype == EV_KEY and code == KEY_VOLUMEDOWN:
                    presses.key(value)


def main() -> int:
    presses = Presses(sense_emit)
    while True:
        if DISABLE.exists():
            print(f"lynx-key-sense: disabled by {DISABLE}", flush=True)
            time.sleep(60)
            continue
        path = find_device()
        if path is None:
            time.sleep(60)                 # the key driver is not loaded (lynx-keys); look again later
            continue
        print(f"lynx-key-sense: listening on {path}", flush=True)
        try:
            read_events(path, presses)
        except OSError as exc:
            print(f"lynx-key-sense: {path}: {exc}", flush=True)
        time.sleep(5)


if __name__ == "__main__":
    raise SystemExit(main())
