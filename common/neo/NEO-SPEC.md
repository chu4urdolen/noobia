# Neo: the NanoPi NEO Noob (spec, 2026-12-09)

A NanoPi NEO that becomes a Noob (Noob fleet): USB network link to Iris, an
audio HAT (PCM5102A), LED/IR, noob-ctl tools.

**Home:** common/neo (moved from /noobia/neo on 2026-11-21 per Noob). The
compatibility symlink /noobia/neo -> common/neo stays because the 4.7 GB
ESP-IDF build cache under deps/ has baked absolute paths.

**Header wiring (confirmed by Noob 2026-10-04):** SH1107 OLED on 1,3,5,6;
10 LEDs on 7,11,12,13,15,19,21,22,23,24 (470 ohm, 5 mA); GND on 9,14.

**Current state:** tools and recipes ready in common/neo; the board awaits
the Nexus setup (noob_fleet). No live state yet.

**Open work:** bring the Neo up once the fleet work reaches it.
