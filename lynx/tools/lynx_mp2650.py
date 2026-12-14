#!/usr/bin/env python3
"""Decode Lynx's MP2650 charger snapshot (lynx-mp2650-monitor) into JSON.

Reads /sys/bus/i2c/devices/1-005c/mp2650_snapshot (or --file / stdin '-').
Register meanings: OnePlusOSS vendor/oplus/kernel/charger/charger_ic/oplus_mp2650.h.
Read-only: never writes to the chip.
"""
import argparse
import json
import sys
from pathlib import Path

SNAPSHOT = Path("/sys/bus/i2c/devices/1-005c/mp2650_snapshot")
CHARGE_STATUS = {0: "not_charging", 1: "pre_charge", 2: "fast_charge", 3: "charge_done"}
NTC = {0: "normal", 1: "cold", 2: "cool", 3: "warm", 4: "hot"}
CHARGE_FAULT = {0: "normal", 1: "input_fault", 2: "thermal_shutdown", 3: "safety_timeout"}
CELLS = {0: 2, 1: 3, 2: 4}
WATCHDOG = {0: "disabled", 1: "40s", 2: "80s", 3: "160s"}
FAST_TIMER = {0: "5h", 1: "8h", 2: "12h", 3: "20h"}


def parse(text):
    raw = {}
    for line in text.splitlines():
        key, _, value = line.partition("=")
        if key.startswith(("byte_", "word_")):
            raw[key] = int(value)
    return raw


def adc(word, step):
    return None if word is None or word < 0 else round((word >> 6) * step, 1)


def decode(raw):
    b = {int(k[5:], 16): v for k, v in raw.items() if k.startswith("byte_")}
    w = {int(k[5:], 16): v for k, v in raw.items() if k.startswith("word_")}
    errors = {f"0x{r:02x}": v for r, v in {**b, **w}.items() if v < 0}
    out = {"read_errors": errors}
    if any(b.get(r, -1) < 0 for r in (0x00, 0x02, 0x04, 0x07, 0x08, 0x09, 0x13, 0x14)):
        out["ok"] = False
        return out
    r13, r14 = b[0x13], b[0x14]
    out.update({
        "ok": True,
        "input_current_limit_mA": (b[0x00] & 0x7F) * 50,
        "vin_dpm_mV": b[0x01] * 100 if b.get(0x01, -1) >= 0 else None,
        "charge_current_mA": b[0x02] * 50,
        "precharge_current_mA": ((b[0x03] >> 4) & 0x0F) * 60 if b.get(0x03, -1) >= 0 else None,
        "termination_current_mA": (b[0x03] & 0x0F) * 100 if b.get(0x03, -1) >= 0 else None,
        "charge_voltage_mV": round((37125 + ((b[0x04] >> 1) & 0x3F) * 125) / 10, 1),
        "cells": CELLS.get((b[0x07] >> 6) & 0x03, "?"),
        "charge_enabled": bool(b[0x08] & 0x10),
        "otg_enabled": bool(b[0x08] & 0x20),
        "battery_fet_enabled": bool(b[0x08] & 0x02),
        "watchdog": WATCHDOG[(b[0x09] >> 4) & 0x03],
        "charge_timer_enabled": bool(b[0x09] & 0x08),
        "fast_charge_timer": FAST_TIMER[(b[0x09] >> 1) & 0x03],
        "status": {
            "vin_power_good": not (r13 & 0x02),
            "charging": CHARGE_STATUS[(r13 >> 2) & 0x03],
            "input_dpm_active": bool(r13 & 0x10),
            "aicl_max_input_detected": bool(r13 & 0x20),
            "vsys_undervoltage": bool(r13 & 0x40),
            "battery_uvlo": bool(r13 & 0x80),
        },
        "faults": {
            "ntc": NTC.get(r14 & 0x07, f"code{r14 & 0x07}"),
            "battery_ovp": bool(r14 & 0x08),
            "charge": CHARGE_FAULT[(r14 >> 4) & 0x03],
            "otg": bool(r14 & 0x40),
            "watchdog": bool(r14 & 0x80),
        },
        "adc": {
            "battery_mV": adc(w.get(0x16), 12.5),
            "system_mV": adc(w.get(0x18), 12.5),
            "charge_current_mA": adc(w.get(0x1A), 12.5),
            "input_mV": adc(w.get(0x1C), 25),
            "input_current_mA": adc(w.get(0x1E), 6.25),
            "system_power_mW": adc(w.get(0x26), 125),
            "discharge_current_mA": adc(w.get(0x28), 12.5),
        },
    })
    return out


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--file", default=str(SNAPSHOT), help="snapshot path, or - for stdin")
    parser.add_argument("--raw", action="store_true", help="include raw register values")
    args = parser.parse_args(argv)
    try:
        text = sys.stdin.read() if args.file == "-" else Path(args.file).read_text()
    except OSError as exc:
        print(json.dumps({"ok": False, "error": f"snapshot unreadable: {exc}",
                          "hint": "load lynx-mp2650-monitor.ko allow_reads=1"}))
        return 1
    raw = parse(text)
    result = decode(raw)
    if args.raw:
        result["raw"] = raw
    print(json.dumps(result, indent=1))
    return 0 if result.get("ok") else 1


if __name__ == "__main__":
    sys.exit(main())
