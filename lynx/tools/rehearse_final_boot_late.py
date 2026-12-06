#!/usr/bin/env python3
"""Timing sweeps for a V55-family image (about 8 min, offline): every start here is healthy in the end,
so every one must hand over.

late    the battery cools after a long wait, so the parent's 190 s deadline check falls somewhere in the
        middle of a healthy start (an early SoC outage shifts the phase second by second)
outage  a 25 s SoC outage or heat spike begins at each moment of a normal start

Usage: rehearse_final_boot_late.py IMAGE   exit 0 only if every start hands over.
"""
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
import rehearse_final_boot as r  # noqa: E402

image = Path(sys.argv[1]).read_bytes()
cases = []
for cool in (163, 167, 171, 175):
    for shift in range(10):
        early = [(0, "soc", "bad"), (shift, "soc", 44000)] if shift else []
        cases.append((f"late cool={cool} shift={shift}", 46000, early + [(cool, "battery", 34000)], 290))
for value in ("bad", 70000):
    for at in [*range(2, 18, 3), *range(18, 46), *range(46, 56, 3)]:
        cases.append((f"outage soc={value} from {at} s", 34000, [(at, "soc", value), (at + 25, "soc", 44000)], 260))
with ThreadPoolExecutor(60) as pool:
    results = list(pool.map(lambda c: (c[0], r.rehearse(image, c[1], 44000, c[2], c[3], follow_retries=True)), cases))
bad = [(name, o) for name, o in results if not o["handover_reached"]]
for name, o in bad:
    refused = [l for l in o["boot_log"] if l][-2:]
    print(f"MISS {name}: t={o['seconds']} {refused} | {o['health_tail'][-1][:90]}")
print(f"{len(results)} starts, misses: {len(bad)}")
sys.exit(bool(bad))
