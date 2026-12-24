#!/usr/bin/env python3
"""How busy the radio air is, for a Noob with an Ubertooth or a spare Wi-Fi adapter.

``ble_air level.<name>`` and ``wifi_air level.<name>``, only when the level changes. Listening is passive on Bluetooth; the Wi-Fi
side only reads the ordinary scan the system makes anyway. Neighbours are people: addresses are held in memory only long enough to
count different ones, network names are not even asked for, and only a number leaves this file. A phone changes its Bluetooth address
now and then, so the count is "about", not a count of people.
"""
from __future__ import annotations

import os
from pathlib import Path
import re
import subprocess
import sys

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
if str(NOOBIA) not in sys.path:
    sys.path.insert(0, str(NOOBIA))

from common.autonomy.sensekit.kit import Event, Sense, band  # noqa: E402

_ADVERTISER = re.compile(r"\bAdvA:\s*([0-9a-f]{2}(?::[0-9a-f]{2}){5})", re.I)


def count_advertisers(text: str) -> int:
    return len({m.lower() for m in _ADVERTISER.findall(text)})


def ubertooth_count(seconds: int = 10, run=subprocess.run) -> int:
    """Listen on one advertising channel; SIGINT lets the Ubertooth stop its radio cleanly."""
    done = run(["timeout", "-s", "INT", "-k", "3", str(seconds), "ubertooth-btle", "-n"],
               capture_output=True, text=True, errors="replace", timeout=seconds + 8)
    if done.returncode not in (0, 124):
        raise RuntimeError(f"ubertooth-btle ended with {done.returncode}")
    return count_advertisers(done.stdout)


def adapter(usb_id: str, root: Path = Path("/sys/class/net")) -> str:
    """The network name of a USB adapter (wlan1 and wlan2 may change places at any boot)."""
    for net in sorted(root.glob("*")):
        usb = (net / "device").resolve().parent
        try:
            found = (usb / "idVendor").read_text().strip() + ":" + (usb / "idProduct").read_text().strip()
        except OSError:
            continue
        if found == usb_id:
            return net.name
    raise RuntimeError(f"no network adapter {usb_id}")


def wifi_count(usb_id: str, run=subprocess.run, find=adapter) -> int:
    """Access points in NetworkManager's own latest scan (it scans every two minutes; asking for one needs rights we do not have).
    None at all is an error: Syra's adapter hung on 2026-12-24 and looked exactly like silence."""
    done = run(["nmcli", "-t", "-f", "FREQ", "dev", "wifi", "list", "ifname", find(usb_id), "--rescan", "no"],
               capture_output=True, text=True, timeout=25)
    if done.returncode:
        raise RuntimeError(f"nmcli ended with {done.returncode}")
    count = sum(bool(line.strip()) for line in done.stdout.splitlines())
    if not count:
        raise RuntimeError("the adapter hears nothing at all; it is probably hung")
    return count


class Air(Sense):
    """levels: (name, highest count) in rising order, the last without a limit."""

    def __init__(self, name, counter, levels, words, hysteresis=2):
        self.name, self.counter, self.levels, self.words, self.hysteresis = name, counter, levels, words, hysteresis

    def observe(self):
        return {"count": self.counter()}

    def detect(self, prev, obs, now):
        level = band(obs["count"], self.levels, prev.get("level"), hysteresis=self.hysteresis)
        events = []
        if prev.get("level") and level != prev["level"]:
            events.append(Event(f"level.{level}", {"count": obs["count"], "before": prev["level"]},
                                self.words.format(level=level, count=obs["count"]), priority=1, cooldown_s=1800, key="level"))
        return events, {"level": level, "count": obs["count"]}


def ble_air(counter=ubertooth_count):
    return Air("ble_air", counter, [("quiet", 5), ("lively", 25), ("crowded", None)],
               "The Bluetooth air is {level}, about {count} devices")


def wifi_air(usb_id, counter=None):
    return Air("wifi_air", counter or (lambda: wifi_count(usb_id)), [("quiet", 5), ("lively", 25), ("crowded", None)],
               "The Wi-Fi air is {level}, {count} access points")
