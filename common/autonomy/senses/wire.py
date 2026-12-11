#!/usr/bin/env python3
"""Wire sense: is my link to Nexus alive, and can I trust my own clock? (Watcher stage 1.2.)

Passive first. Nexus writes the machine's Forge talk `presence.json` every ~20 s, so:
- a fresh heartbeat means Nexus reached us; nothing is sent to learn that;
- the file's mtime (our clock) against the heartbeat inside it (Nexus's clock) is the drift.
Only when the heartbeat goes silent does it make ONE bounded TCP connect to Nexus's own
service (connect, close, no payload) to tell "Nexus is quiet" from "my link is down".
The uplink comes from /sys/class/net and /proc/net/wireless (reads, never a scan), and the
boot offset from boot_clock.py's early-boot record.

  wire.py --config CONFIG.json [--dry-run]
"""
from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import socket
import sys
import time

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
if str(NOOBIA) not in sys.path:
    sys.path.insert(0, str(NOOBIA))

from common.autonomy.sensekit.kit import Event, band, run_sense  # noqa: E402
from common.autonomy.senses.base import boot_id, clock_synced, log_run, temperature_c  # noqa: E402

NAME = "wire"
URGENT, WARN, ROUTINE = 1, 3, 5
SIGNAL = [("weak", -75.0), ("ok", None)]


def default_iface(route_file: str = "/proc/net/route"):
    try:
        for line in Path(route_file).read_text().splitlines()[1:]:
            parts = line.split()
            if len(parts) > 2 and parts[1] == "00000000":
                return parts[0]
    except OSError:
        pass
    return None


def iface_state(name: str, root: str = "/sys/class/net", wireless: str = "/proc/net/wireless") -> dict:
    base = Path(root) / name

    def read(rel, cast=str):
        try:
            return cast((base / rel).read_text().strip())
        except (OSError, ValueError):
            return None
    state = {"oper": read("operstate"), "carrier": read("carrier", int),
             "errors": sum(v or 0 for v in (read("statistics/rx_errors", int), read("statistics/tx_errors", int)))}
    try:
        for line in Path(wireless).read_text().splitlines()[2:]:
            head, _, rest = line.partition(":")
            if head.strip() == name:
                state["signal_dbm"] = float(rest.split()[2].rstrip("."))
    except (OSError, ValueError, IndexError):
        pass
    return state


def probe(host: str, port: int, timeout_s: float) -> str:
    """One TCP connect and close; returns 'ok' or a short reason."""
    try:
        with socket.create_connection((host, port), timeout=timeout_s):
            return "ok"
    except OSError as exc:
        return type(exc).__name__


def stamp(t: float) -> str:
    return datetime.fromtimestamp(t, timezone.utc).strftime("%Y%m%dT%H%M%SZ")


class Wire:
    def __init__(self, config: dict, now_fn=time.time, synced_fn=clock_synced, temp_fn=temperature_c,
                 probe_fn=probe, iface_fn=iface_state, route_fn=default_iface, uptime_fn=None):
        self.c, self.now_fn, self.synced_fn, self.temp_fn = config, now_fn, synced_fn, temp_fn
        self.probe_fn, self.iface_fn, self.route_fn = probe_fn, iface_fn, route_fn
        self.uptime_fn = uptime_fn or (lambda: float(Path("/proc/uptime").read_text().split()[0]))

    def observe(self) -> dict:
        c, now = self.c, self.now_fn()
        obs = {"boot": boot_id(c.get("boot_id_file", "/proc/sys/kernel/random/boot_id")),
               "synced": self.synced_fn(), "temp_c": self.temp_fn()}
        if obs["temp_c"] is not None and obs["temp_c"] >= c.get("pause_temp_c", 80):
            obs["paused"] = True
            return obs
        presence = Path(c["presence"])
        try:
            mtime = presence.stat().st_mtime
            heartbeat = float(json.loads(presence.read_text())["heartbeat"])
            obs["presence_age_s"] = round(now - mtime, 1)
            obs["drift_s"] = round(mtime - heartbeat, 2)
        except (OSError, ValueError, KeyError, TypeError):
            obs["presence_age_s"] = None
        silent = obs["presence_age_s"] is None or obs["presence_age_s"] > c["nexus"].get("silent_after_s", 120)
        if silent:
            n = c["nexus"]
            obs["probe"] = self.probe_fn(n["host"], int(n["port"]), float(n.get("timeout_s", 3)))
        iface = c.get("iface") or self.route_fn()
        obs["iface"] = iface
        if iface:
            obs.update({f"link_{k}": v for k, v in self.iface_fn(iface).items()})
        try:
            record = json.loads(Path(c["boot_clock"]).read_text())
            if record.get("boot") == obs["boot"]:
                obs["boot_clock"] = record
        except (OSError, ValueError):
            pass
        obs["uptime"] = self.uptime_fn()
        return obs

    def detect(self, prev: dict, obs: dict, now: float):
        events, state, boot, c = [], dict(prev), obs["boot"], self.c

        def say(event, priority, text, **fields):
            events.append(Event(event, {"boot": boot, **fields}, text, priority=priority))
        if obs.get("paused"):
            return events, state

        silent = obs["presence_age_s"] is None or obs["presence_age_s"] > c["nexus"].get("silent_after_s", 120)
        if silent and not prev.get("silent"):
            said = "Nexus is quiet but answers" if obs.get("probe") == "ok" else "Nexus does not answer"
            say("nexus.silent", WARN, f"no word from Nexus for {obs['presence_age_s']} s; {said}",
                age_s=obs["presence_age_s"], probe=obs.get("probe"))
        elif prev.get("silent") and not silent:
            say("nexus.back", ROUTINE, "Nexus is reaching me again", age_s=obs["presence_age_s"])
        state["silent"] = silent

        drifting = prev.get("drifting", False)
        if obs["synced"] and not silent and obs.get("drift_s") is not None:
            drifting = abs(obs["drift_s"]) > c.get("drift_warn_s", 2.0)
            if drifting and not prev.get("drifting"):
                say("clock.drift", WARN, f"my clock and Nexus's differ by {obs['drift_s']} s", drift_s=obs["drift_s"])
            elif prev.get("drifting") and not drifting:
                say("clock.agrees", ROUTINE, "my clock agrees with Nexus again", drift_s=obs["drift_s"])
        state["drifting"] = drifting

        record = obs.get("boot_clock")
        if record and obs["synced"] and prev.get("boot_reported") != boot:
            true_boot = now - obs["uptime"]
            told_boot = record["realtime"] - record["uptime"]
            fields = {"offset_s": round(true_boot - told_boot, 1)}
            text = f"at boot my clock was {fields['offset_s']} s off"
            if record.get("saved_clock") and record["saved_clock"] <= true_boot:   # later = touched since: not the dark time
                fields.update(saved=stamp(record["saved_clock"]), dark_s=round(true_boot - record["saved_clock"]))
                text += f"; saved clock {fields['saved']}, dark about {fields['dark_s']} s"
            say("clock.boot", ROUTINE, text, **fields)
            state["boot_reported"] = boot

        if obs.get("iface"):
            up = obs.get("link_oper") == "up" and obs.get("link_carrier") == 1
            if prev.get("link_up", True) and not up:
                say("uplink.down", URGENT, f"{obs['iface']} is down", iface=obs["iface"], oper=obs.get("link_oper"))
            elif up and prev.get("link_up") is False:
                say("uplink.up", ROUTINE, f"{obs['iface']} is up again", iface=obs["iface"])
            state["link_up"] = up
            errors, before = obs.get("link_errors") or 0, prev.get("errors")
            if before is not None and errors - before >= c.get("errors_warn", 50):
                say("uplink.errors", WARN, f"{errors - before} new link errors", iface=obs["iface"], new=errors - before)
            state["errors"] = errors
            if obs.get("link_signal_dbm") is not None:
                level = band(obs["link_signal_dbm"], SIGNAL, prev.get("signal"), hysteresis=5.0)
                if level == "weak" and prev.get("signal") != "weak":
                    say("uplink.weak", WARN, f"signal {obs['link_signal_dbm']} dBm", dbm=obs["link_signal_dbm"])
                elif level == "ok" and prev.get("signal") == "weak":
                    say("uplink.strong", ROUTINE, f"signal {obs['link_signal_dbm']} dBm", dbm=obs["link_signal_dbm"])
                state["signal"] = level
        else:
            if prev.get("route", True):
                say("uplink.no_route", URGENT, "no default route")
        state["route"] = bool(obs.get("iface"))
        return events, state


def run(config: dict, dry_run: bool = False, sense_mod=None, **kw):
    wire, seen = Wire(config, **kw), {}

    def observe():
        seen.update(wire.observe())
        return seen
    result, code = run_sense(NAME, observe, wire.detect, dry_run=dry_run, state_file=config["state"],
                             now=wire.now_fn(), sense_mod=None if dry_run else sense_mod)
    if not dry_run:
        log_run(config["log"], result, seen)
    return result, code


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--config", required=True)
    parser.add_argument("--dry-run", action="store_true", help="observe and print; emit, save and log nothing")
    args = parser.parse_args(argv)
    try:
        config = json.loads(Path(args.config).read_text(encoding="utf-8"))
        from common.autonomy import sense
        result, code = run(config, dry_run=args.dry_run, sense_mod=sense)
    except Exception as exc:
        print(json.dumps({"ok": False, "sense": NAME, "error": f"{type(exc).__name__}: {exc}"}))
        return 1
    print(json.dumps(result))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
