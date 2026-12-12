#!/usr/bin/env python3
"""iris-links: are Iris's production links up? Read-only, bounded, JSON out.

Tom, 2026-12-12: Iris is reached over Wi-Fi and BLE; Neo's Ethernet to Nexus
is for debugging only. This checks, from Nexus:

  ble     Iris's ESP32 answers WIFI_STATUS over BLE (irisctl), which also gives
  wifi    her Wi-Fi state: connected, RSSI, and IP
  ping    her Wi-Fi IP answers from Nexus
  tunnel  Neo answers through its reverse SSH tunnel (Nexus 127.0.0.1:2222),
          and its default route goes out through Iris (USB, 192.168.77.1)
  debug   the Ethernet cable's carrier (information only; never a failure)

It never uses Iris's USB NRP port (single client, #1205), so it can't preempt
the relay. Exit 0 when every production link is up, 1 otherwise.

  iris-links            # one check, JSON
  iris-links --watch    # for the timer: also log one sense line when a link
                        # changes, and keep state in $IRIS_LINKS_STATE
"""
from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import syslog
import time
from pathlib import Path

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
IRISCTL = NOOBIA / "iris/tools/irisctl"
KEY = os.environ.get("IRIS_TUNNEL_KEY", "/home/aria/.ssh/noobia_neo")
USERS = os.environ.get("IRIS_TUNNEL_USERS", "iris,noob").split(",")  # noob until Aria's rename
PORT = os.environ.get("IRIS_TUNNEL_PORT", "2222")
NEXUS_IF = os.environ.get("IRIS_LINKS_IF", "wlx20e017103ffb")        # MTEL-4064 adapter
DEBUG_IF = os.environ.get("IRIS_DEBUG_IF", "enp34s0")
STATE = Path(os.environ.get("IRIS_LINKS_STATE",
                            str(Path.home() / ".local/state/noobia/iris-links.json")))
WEAK_RSSI = -75


def run(cmd: list[str], timeout: int) -> tuple[int, str]:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, stdin=subprocess.DEVNULL)
        return p.returncode, (p.stdout + p.stderr).strip()
    except subprocess.TimeoutExpired:
        return 124, f"timed out after {timeout} s"
    except OSError as exc:
        return 127, str(exc)


def check_ble_wifi() -> tuple[dict, dict]:
    code, out = run([str(IRISCTL), "wifi-status"], 60)
    m = re.search(r"OK value=(-?\d+) detail=connected=(\d) configured=(\d) ip=(\S+)", out)
    if code != 0 or not m:
        tail = out.splitlines()[-1][:160] if out else ""
        return {"up": False, "error": tail or f"exit {code}"}, {"up": None, "error": "unknown: BLE down"}
    rssi, connected, configured, ip = int(m[1]), m[2] == "1", m[3] == "1", m[4]
    wifi = {"up": connected, "rssi": rssi, "ip": ip, "configured": configured}
    if connected and rssi < WEAK_RSSI:
        wifi["note"] = f"weak signal ({rssi} dBm)"
    return {"up": True}, wifi


def check_ping(ip: str | None) -> dict:
    if not ip or ip == "0.0.0.0":
        return {"up": False, "error": "no Wi-Fi IP"}
    code, out = run(["ping", "-c", "2", "-W", "2", "-I", NEXUS_IF, ip], 10)
    m = re.search(r"= [\d.]+/([\d.]+)/", out)
    return {"up": code == 0, **({"rtt_ms": float(m[1])} if m else {}), **({} if code == 0 else {"error": "no reply"})}


def check_tunnel() -> dict:
    last = ""
    for user in USERS:
        code, out = run(["ssh", "-o", "BatchMode=yes", "-o", "ConnectTimeout=8", "-o", "HostKeyAlias=10.42.77.28",
                         "-i", KEY, "-p", PORT, f"{user}@127.0.0.1",
                         "hostname; ip route show default"], 25)
        if code == 0:
            lines = out.splitlines()
            via_iris = any("192.168.77.1" in l for l in lines[1:])
            return {"up": True, "user": user, "host": lines[0] if lines else "",
                    "default_via_iris": via_iris}
        last = out.splitlines()[-1][:160] if out else f"exit {code}"
    return {"up": False, "error": last}


def check_debug() -> dict:
    try:
        carrier = Path(f"/sys/class/net/{DEBUG_IF}/carrier").read_text().strip() == "1"
    except OSError:
        carrier = False
    return {"carrier": carrier, "role": "debug only"}


def check() -> dict:
    ble, wifi = check_ble_wifi()
    links = {"ble": ble, "wifi": wifi, "ping": check_ping(wifi.get("ip")), "tunnel": check_tunnel(),
             "debug_ethernet": check_debug()}
    production = ("ble", "wifi", "ping", "tunnel")
    links["ok"] = all(links[k].get("up") for k in production)
    links["down"] = [k for k in production if not links[k].get("up")]
    links["at"] = time.strftime("%Y-%m-%dT%H:%M:%S%z")
    return links


def watch(now: dict) -> None:
    """Log one sense line per link change (NOOBIA P<n> iris link.<state>), keep state."""
    try:
        before = json.loads(STATE.read_text())
    except (OSError, ValueError):
        before = {}
    for k in ("ble", "wifi", "ping", "tunnel"):
        was, cur = (before.get(k) or {}).get("up"), now[k].get("up")
        if was != cur and cur is not None:
            prio = 5 if cur else 3
            detail = now[k].get("error") or now[k].get("note") or ""
            syslog.openlog("iris-links", 0, syslog.LOG_USER)
            syslog.syslog(syslog.LOG_NOTICE,
                          f"NOOBIA P{prio} iris link.{'up' if cur else 'down'} link={k} | "
                          f"Iris's {k} link is {'up' if cur else 'DOWN'}{': ' + detail if detail else ''}")
    STATE.parent.mkdir(parents=True, exist_ok=True)
    tmp = STATE.with_suffix(".tmp")
    tmp.write_text(json.dumps(now, indent=1))
    tmp.replace(STATE)


def main() -> int:
    now = check()
    if "--watch" in sys.argv[1:]:
        watch(now)
    print(json.dumps(now))
    return 0 if now["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
