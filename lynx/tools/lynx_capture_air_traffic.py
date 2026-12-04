#!/usr/bin/env python3
"""lynx_capture_air_traffic: Packet capture and air traffic inspector for Lynx (Banshee, 2026-11-28).

Captures network frames across air interfaces into a temporary .pcap file,
sweeps all 2.4GHz and 5GHz Wi-Fi channels without disrupting the active connection,
and returns full parsed packet records with channel airspace telemetry.

Boundary (Lynx's own, Council of Noobia #1; LNX-25): the packet capture records
only her OWN conversations. tcpdump runs without promiscuous mode (-p) and with
own_traffic_filter(), so other machines' broadcast and multicast frames are not
kept. The channel sweep reads only Wi-Fi beacons (access-point names and signal).
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import re
import signal
import subprocess
import sys
import time

PCAP_PATH = Path("/run/lynx/air_capture.pcap")
REPORT_PATH = Path("/run/lynx/air_capture_report.txt")
DEFAULT_SECONDS = 30
MAX_PACKETS = 120
# Unicast IP only: without promiscuous mode these are her own conversations. Link-layer
# "broadcast"/"multicast" do not compile on the "any" interface, so filter at the IP level.
OWN_TRAFFIC_BASE = ["not", "arp", "and", "not", "ip", "multicast", "and", "not", "ip6", "multicast",
                    "and", "not", "dst", "host", "255.255.255.255"]


def own_traffic_filter() -> list[str]:
    """OWN_TRAFFIC_BASE plus 'and not dst host <brd>' for each local IPv4 broadcast address."""
    words = list(OWN_TRAFFIC_BASE)
    try:
        out = subprocess.run(["ip", "-4", "-o", "addr"], capture_output=True, text=True, timeout=5).stdout
    except Exception:
        return words
    for brd in sorted(set(re.findall(r"\bbrd (\d+\.\d+\.\d+\.\d+)", out))):
        words += ["and", "not", "dst", "host", brd]
    return words
TCPDUMP_BIN = "/usr/bin/tcpdump" if Path("/usr/bin/tcpdump").exists() else "/usr/sbin/tcpdump"


def sweep_channels() -> list[dict]:
    """Scan all 2.4 GHz and 5 GHz Wi-Fi channels without dropping association."""
    cmd = ["/usr/sbin/iw", "dev", "wlan0", "scan"]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=14)
        aps = []
        cur: dict = {}
        for line in res.stdout.splitlines():
            line = line.strip()
            if line.startswith("BSS "):
                if cur and cur.get("bssid") and cur["bssid"] != "unknown":
                    aps.append(cur)
                m = re.search(r"([0-9a-fA-F:]{17})", line)
                cur = {"bssid": m.group(1) if m else "unknown", "ssid": "<hidden>", "freq": 0, "signal": 0}
            elif line.startswith("SSID:"):
                cur["ssid"] = line[5:].strip() or "<hidden>"
            elif line.startswith("freq:"):
                try:
                    cur["freq"] = float(line[5:].strip())
                except ValueError:
                    pass
            elif line.startswith("signal:"):
                m_sig = re.search(r"(-?\d+(?:\.\d+)?)", line)
                if m_sig:
                    try:
                        cur["signal"] = float(m_sig.group(1))
                    except ValueError:
                        pass
        if cur and cur.get("bssid") and cur["bssid"] != "unknown":
            aps.append(cur)
        return aps
    except Exception:
        return []


def capture_packets(iface: str = "any", seconds: int = 30, max_packets: int = 50) -> tuple[int, str]:
    """Capture packets into PCAP_PATH using tcpdump across interfaces."""
    PCAP_PATH.parent.mkdir(parents=True, exist_ok=True)
    if PCAP_PATH.exists():
        PCAP_PATH.unlink(missing_ok=True)

    cmd = [
        TCPDUMP_BIN,
        "-i", iface,
        "-w", str(PCAP_PATH),
        "-c", str(max_packets),
        "-s", "256",
        "-U",
        "-p",
        *own_traffic_filter(),
    ]
    try:
        p = subprocess.Popen(cmd, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        t_end = time.time() + max(3, min(60, seconds))
        while time.time() < t_end:
            if p.poll() is not None:
                break
            time.sleep(0.5)
        if p.poll() is None:
            p.send_signal(signal.SIGINT)
            try:
                p.wait(timeout=2)
            except subprocess.TimeoutExpired:
                p.kill()
    except Exception as exc:
        return 0, str(exc)

    if not PCAP_PATH.exists() or PCAP_PATH.stat().st_size == 0:
        return 0, "No packets captured"

    return PCAP_PATH.stat().st_size, ""


def parse_pcap() -> list[str]:
    """Parse ALL packets from PCAP_PATH into readable one-line summaries."""
    if not PCAP_PATH.exists():
        return []

    cmd = [TCPDUMP_BIN, "-r", str(PCAP_PATH), "-n", "-q"]
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=10)
        lines = []
        for raw in res.stdout.strip().splitlines():
            line = raw.strip()
            if not line or "reading from file" in line or "Warning:" in line:
                continue
            m_time = re.search(r"(\d{2}:\d{2}:\d{2}\.\d{3})", line)
            t_str = m_time.group(1) if m_time else ""
            idx = line.find(t_str)
            content = line[idx + len(t_str):].strip() if idx >= 0 else line
            lines.append(f"[{t_str}] {content}".strip())
        return lines
    except Exception:
        return []


def run(seconds: int = 30, iface: str = "any", max_packets: int = MAX_PACKETS) -> dict:
    # 1. Sweep all Wi-Fi channels for over-the-air beacons
    aps = sweep_channels()

    # 2. Capture packets across requested/all interfaces
    size, err = capture_packets(iface=iface, seconds=seconds, max_packets=max_packets)

    parsed = parse_pcap()
    count = len(parsed)

    # Format ALL captured packets
    header = f"Full air traffic capture ({count} packets from {PCAP_PATH}, {size} bytes, interface={iface}):"
    packet_entries = [f"[{i+1}] {line}" for i, line in enumerate(parsed)]

    # Airspace channels summary (ALL detected APs sorted by signal strength)
    airspace_summary = []
    if aps:
        all_aps = sorted(aps, key=lambda a: a.get("signal", -100), reverse=True)
        airspace_summary.append(f"All {len(all_aps)} Wi-Fi Networks & Channels Detected:")
        for ap in all_aps:
            freq = ap.get("freq", 0)
            ch = int((freq - 2407) / 5) if 2412 <= freq <= 2484 else (int((freq - 5000) / 5) if freq >= 5000 else 0)
            airspace_summary.append(f" * Ch {ch:2d} ({freq:.0f} MHz) [{ap.get('signal', 0):.0f} dBm] SSID: {ap.get('ssid')} (BSSID: {ap.get('bssid')})")

    body_parts = [header]
    if packet_entries:
        body_parts.extend(packet_entries)
    else:
        body_parts.append("(Passive capture window completed: 0 packets captured)")

    if airspace_summary:
        body_parts.append("")
        body_parts.extend(airspace_summary)

    sentence = "\n".join(body_parts)

    # Write full report for Lynx's agent to read directly without syslog truncation
    try:
        REPORT_PATH.parent.mkdir(parents=True, exist_ok=True)
        tmp_rep = REPORT_PATH.with_suffix(".tmp")
        tmp_rep.write_text(sentence + "\n", encoding="utf-8")
        os.chmod(tmp_rep, 0o644)
        os.replace(tmp_rep, REPORT_PATH)
    except OSError:
        pass

    summary = {
        "packets_captured": count,
        "airspace_networks_found": len(aps),
        "interface": iface,
        "window_seconds": seconds,
        "pcap_size_bytes": size,
    }
    top_ssids = []
    if aps:
        for ap in sorted(aps, key=lambda a: a.get("signal", -100), reverse=True)[:5]:
            s = str(ap.get("ssid") or "").strip()
            if s and s != "<hidden>" and s not in top_ssids:
                top_ssids.append(s)
    summary["top_ssids"] = top_ssids

    return {
        "ok": True,
        "pcap_file": str(PCAP_PATH),
        "packets_count": count,
        "airspace_aps_count": len(aps),
        "sentence": sentence,
        "summary": summary,
    }


def _emit_sense(res: dict) -> None:
    """Emit a single-line NOOBIA P20 sense so Lynx always sees her air capture results."""
    try:
        import syslog
        s = res.get("summary") or {}
        iface = s.get("interface", "any")
        count = int(res.get("packets_count", 0))
        aps = int(res.get("airspace_aps_count", 0))
        ssids = s.get("top_ssids") or []
        ssid_note = f" (top SSIDs: {', '.join(ssids[:4])})" if ssids else ""
        text = (
            f"Air traffic capture on {iface} captured {count} packets "
            f"and detected {aps} Wi-Fi networks{ssid_note}."
        )
        syslog.openlog(ident="noobia-sense", facility=syslog.LOG_USER)
        syslog.syslog(
            syslog.LOG_NOTICE,
            f"NOOBIA P20 netdiag air_capture iface={iface} count={count} aps={aps} | {text}",
        )
        syslog.closelog()
    except Exception:
        pass


def main():
    parser = argparse.ArgumentParser(description="Capture all air traffic and sweep channels")
    parser.add_argument("--seconds", type=int, default=DEFAULT_SECONDS, help="Capture duration in seconds (5..60)")
    parser.add_argument("--interface", type=str, default="any", help="Network interface (default: any)")
    parser.add_argument("--max-packets", type=int, default=MAX_PACKETS, help="Maximum packets to capture")
    parser.add_argument("--fork", action="store_true", help="Run capture detached in background")
    args = parser.parse_args()

    if args.fork:
        pid = os.fork()
        if pid > 0:
            print(json.dumps({
                "ok": True,
                "status": "started",
                "sentence": f"All-channel air traffic capture detached for {args.seconds}s on {args.interface}."
            }))
            sys.stdout.flush()
            os._exit(0)
        os.setsid()
        devnull = os.open(os.devnull, os.O_RDWR)
        for fd in (0, 1, 2):
            os.dup2(devnull, fd)
        if devnull > 2:
            os.close(devnull)
        res = run(seconds=args.seconds, iface=args.interface, max_packets=args.max_packets)
        _emit_sense(res)
        sys.exit(0)

    res = run(seconds=args.seconds, iface=args.interface, max_packets=args.max_packets)
    _emit_sense(res)
    print(json.dumps(res, indent=2))


if __name__ == "__main__":
    main()
