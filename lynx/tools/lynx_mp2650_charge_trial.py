#!/usr/bin/env python3
"""Attended MP2650 charge-current trial on Lynx (Tom present, 2026-12-14).

Loads lynx-mp2650-monitor (read-only, if absent) and lynx-mp2650-charge
(max_ma), steps REG02 through --steps for --minutes each, samples the
MP2650 ADC, gauge and SoC temperature every 30 s, aborts at battery >= 37 C
or SoC >= 60 C or any MP2650 fault, and always unloads lynx-mp2650-charge at
the end (its remove() restores the original REG02). Samples go to
lynx/logs/mp2650-charge-trial-<stamp>/samples.jsonl.
"""
import argparse
import json
import subprocess
import sys
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "tools"))
from lynx_wifi_v19_contact import ssh_command  # noqa: E402
import lynx_mp2650  # noqa: E402

BUILD = ROOT / "linux-port/artifacts/mp2650-monitor-build-20261214"
MONITOR = BUILD / "module/lynx-mp2650-monitor.ko"
CHARGE = BUILD / "charge/lynx-mp2650-charge.ko"
DEV = "/sys/bus/i2c/devices/1-005c"
BATTERY_ABORT_mC = 37000
SOC_ABORT_mC = 60000


def ssh(cmd, data=None, timeout=30):
    argv = ssh_command("192.168.100.107", cmd)
    argv[-2:-2] = ["-p", "2222"]
    r = subprocess.run(argv, input=data, capture_output=True, timeout=timeout)
    return r.returncode, (r.stdout + r.stderr).decode().strip()


def sample(tag, log):
    code, snap = ssh(f"cat {DEV}/mp2650_snapshot")
    _, other = ssh("cat /sys/bus/i2c/devices/7-0055/battery_snapshot; "
                   "cat /sys/class/thermal/thermal_zone0/temp")
    # One driver per chip: while lynx-mp2650-charge holds it, the monitor is
    # unloaded and the gauge + SoC readings are the safety inputs.
    mp = lynx_mp2650.decode(lynx_mp2650.parse(snap)) if code == 0 else {}
    if not mp:
        _, ma = ssh(f"cat {DEV}/charge_current_ma")
        mp = {"charge_current_mA": int(ma) if ma.isdigit() else None}
    kv = dict(l.split("=", 1) for l in other.splitlines() if "=" in l)
    row = {"t": time.strftime("%T"), "tag": tag,
           "reg02_mA": mp.get("charge_current_mA"), "adc": mp.get("adc"),
           "faults": mp.get("faults"), "charging": mp.get("status", {}).get("charging"),
           "dpm": mp.get("status", {}).get("input_dpm_active"),
           "gauge_mA": int(kv.get("gauge_current_ma_signed", 0)),
           "batt_mC": int(kv.get("temperature_millidegrees_celsius", 0)),
           "pct": int(kv.get("capacity_percent", -1)),
           "soc_mC": int(other.splitlines()[-1])}
    print(json.dumps(row), flush=True)
    log.write(json.dumps(row) + "\n")
    log.flush()
    return row, mp


def unsafe(row, mp):
    f = mp.get("faults")
    if f is None:   # monitor unloaded: gauge and SoC limits only
        return row["batt_mC"] >= BATTERY_ABORT_mC or row["soc_mC"] >= SOC_ABORT_mC or row["batt_mC"] <= 0
    return (not mp.get("ok") or row["batt_mC"] >= BATTERY_ABORT_mC or row["soc_mC"] >= SOC_ABORT_mC
            or f.get("charge") != "normal" or f.get("battery_ovp") or f.get("ntc") not in ("normal", "cool"))


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--steps", default="600,1000")
    p.add_argument("--minutes", type=float, default=5)
    p.add_argument("--max-ma", type=int, default=1000)
    a = p.parse_args()
    steps = [int(s) for s in a.steps.split(",")]
    out = ROOT / "logs" / f"mp2650-charge-trial-{time.strftime('%Y%m%dT%H%M%S')}"
    out.mkdir(parents=True)
    with open(out / "samples.jsonl", "w") as log:
        if ssh(f"test -e {DEV}/mp2650_snapshot")[0]:
            ssh("cat > /run/lynx/lynx-mp2650-monitor.ko", MONITOR.read_bytes())
            print(ssh("insmod /run/lynx/lynx-mp2650-monitor.ko allow_reads=1; echo rc=$?"))
        row, mp = sample("baseline", log)
        if unsafe(row, mp):
            print("ABORT before start: baseline unsafe", flush=True)
            return 2
        print("monitor out ->", ssh("rmmod lynx_mp2650_monitor; echo rc=$?"))
        ssh("cat > /run/lynx/lynx-mp2650-charge.ko", CHARGE.read_bytes())
        print(ssh(f"insmod /run/lynx/lynx-mp2650-charge.ko allow_writes=1 max_ma={a.max_ma}; echo rc=$?"))
        try:
            if ssh(f"test -e {DEV}/charge_current_ma")[0]:
                print("ABORT: charge module did not attach", flush=True)
                return 4
            for ma in steps:
                print(ssh(f"echo {ma} > {DEV}/charge_current_ma; cat {DEV}/charge_current_ma"), flush=True)
                end = time.time() + a.minutes * 60
                while time.time() < end:
                    time.sleep(30)
                    row, mp = sample(f"{ma}mA", log)
                    if unsafe(row, mp):
                        print("ABORT: limit reached", flush=True)
                        return 3
            return 0
        finally:
            print("unload ->", ssh("rmmod lynx_mp2650_charge; echo rc=$?; "
                                   f"dmesg | grep LYNX_MP2650_CHARGE | tail -2"), flush=True)
            print("monitor in ->", ssh("insmod /run/lynx/lynx-mp2650-monitor.ko allow_reads=1; echo rc=$?"))
            time.sleep(20)
            row, _ = sample("restored", log)
            # Dushich #1588: verify remove() restored the original REG02.
            print("RESTORE_VERIFIED" if row["reg02_mA"] == 300 else
                  f"RESTORE_MISMATCH reg02_mA={row['reg02_mA']}", flush=True)


if __name__ == "__main__":
    sys.exit(main())
