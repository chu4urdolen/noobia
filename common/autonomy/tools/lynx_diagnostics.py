#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"All-in-one read-only LAN, Internet, deep-body & hardware diagnostic suite returning clean JSON data. Use autonomously whenever curious about Wi-Fi quality, Internet routing/DNS/TLS, remote IPs, Noobia fleet health, network security baselines, traffic rates, LAN service discovery, network history, power/thermals/UFS flash wear, audio/OpenRC services, or peripherals. Actions: wifi_link, dns_compare, public_ip, rdap, path_trace, tls_inspect, ntp_and_portal, fleet_health, lan_speed, neighbors, net_security (gateway MAC, DNS & AP BSSID anomaly monitor), traffic (per-interface RX/TX KB/s, drops & TCP retransmissions), service_discovery (LAN SSDP + passive mDNS), net_history (familiar network memory & diffs over time), deep_body (battery, CPU, thermals, audio mute, UFS wear, OpenRC), peripherals (Volume Down, NFC, USB, BT, GNSS).","parameters":{"type":"object","properties":{"action":{"type":"string","enum":["wifi_link","dns_compare","public_ip","rdap","path_trace","tls_inspect","ntp_and_portal","fleet_health","lan_speed","neighbors","net_security","traffic","service_discovery","net_history","deep_body","peripherals"]},"target":{"type":"string","description":"IP or hostname for rdap, dns_compare, path_trace, tls_inspect, wifi_link, or lan_speed."},"port":{"type":"integer","description":"TCP port for tls_inspect (default 443)."},"record":{"type":"string","enum":["A","AAAA","MX","TXT","CNAME","NS"],"description":"DNS record type for dns_compare (default A)."},"iface":{"type":"string","description":"Wi-Fi interface for wifi_link/net_security/net_history (default wlan0)."}},"required":["action"],"additionalProperties":false},"timeout":25}
"""Unified read-only diagnostics + 200x200 P6 PPM live graph popup for Lynx.

Replaces the 4 separate drop-ins (net_doctor, body_doctor, hardware_probes,
internet_doctor) with ONE compact autonomous tool so Lynx's tool palette stays
small while giving her full LAN, Internet, deep-body, and peripheral visibility
— plus live visual bar-graph cards on her HOME screen via /run/lynx/sketchbook_popup.{ppm,meta}.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import sys
import time

HERE = Path(__file__).resolve().parent
if str(HERE) not in sys.path:
    sys.path.insert(0, str(HERE))

# Pure-stdlib 3x5 pixel bitmap font (uppercase, digits, basic punctuation) for 200x200 PPM charts.
_FONT3X5 = {
    "0": ("111", "101", "101", "101", "111"), "1": ("010", "110", "010", "010", "111"),
    "2": ("111", "001", "111", "100", "111"), "3": ("111", "001", "111", "001", "111"),
    "4": ("101", "101", "111", "001", "001"), "5": ("111", "100", "111", "001", "111"),
    "6": ("111", "100", "111", "101", "111"), "7": ("111", "001", "010", "010", "010"),
    "8": ("111", "101", "111", "101", "111"), "9": ("111", "101", "111", "001", "111"),
    "A": ("010", "101", "111", "101", "101"), "B": ("110", "101", "110", "101", "110"),
    "C": ("111", "100", "100", "100", "111"), "D": ("110", "101", "101", "101", "110"),
    "E": ("111", "100", "110", "100", "111"), "F": ("111", "100", "110", "100", "100"),
    "G": ("111", "100", "101", "101", "111"), "H": ("101", "101", "111", "101", "101"),
    "I": ("111", "010", "010", "010", "111"), "J": ("001", "001", "001", "101", "111"),
    "K": ("101", "101", "110", "101", "101"), "L": ("100", "100", "100", "100", "111"),
    "M": ("101", "111", "101", "101", "101"), "N": ("111", "101", "101", "101", "101"),
    "O": ("111", "101", "101", "101", "111"), "P": ("111", "101", "111", "100", "100"),
    "Q": ("111", "101", "101", "111", "001"), "R": ("110", "101", "110", "101", "101"),
    "S": ("111", "100", "111", "001", "111"), "T": ("111", "010", "010", "010", "010"),
    "U": ("101", "101", "101", "101", "111"), "V": ("101", "101", "101", "101", "010"),
    "W": ("101", "101", "101", "111", "101"), "X": ("101", "101", "010", "101", "101"),
    "Y": ("101", "101", "010", "010", "010"), "Z": ("111", "001", "010", "100", "111"),
    ".": ("000", "000", "000", "000", "010"), ":": ("000", "010", "000", "010", "000"),
    "-": ("000", "000", "111", "000", "000"), "+": ("000", "010", "111", "010", "000"),
    "/": ("001", "001", "010", "100", "100"), "%": ("101", "001", "010", "100", "101"),
    " ": ("000", "000", "000", "000", "000"), "_": ("000", "000", "000", "000", "111"),
}

POPUP_SIZE = 200
POPUP_DURATION_S = 30


def _display_dir() -> Path:
    return Path(os.environ.get("NOOBIA_DIAG_DISPLAY_DIR", os.environ.get("NOOBIA_SKETCHBOOK_DISPLAY_DIR", "/run/lynx")))


def render_bar_chart_ppm(title: str, subtitle: str, rows: list[tuple[str, float, float, str, tuple[int, int, int]]]) -> bytes:
    """Render a crisp 200x200 dark-mode diagnostic bar chart as P6 PPM bytes.

    Each row is (label, value, max_value, value_text, (r, g, b)).
    """
    w = h = POPUP_SIZE
    buf = bytearray(w * h * 3)

    def fill_rect(x0: int, y0: int, x1: int, y1: int, rgb: tuple[int, int, int]) -> None:
        r, g, b = rgb
        x0, x1 = max(0, x0), min(w, x1)
        y0, y1 = max(0, y0), min(h, y1)
        for y in range(y0, y1):
            row_off = y * w * 3
            for x in range(x0, x1):
                i = row_off + x * 3
                buf[i] = r
                buf[i + 1] = g
                buf[i + 2] = b

    def draw_text(x: int, y: int, text: str, rgb: tuple[int, int, int], scale: int = 2) -> None:
        cx = x
        for ch in text.upper():
            glyph = _FONT3X5.get(ch, _FONT3X5[" "])
            for gy, line in enumerate(glyph):
                for gx, bit in enumerate(line):
                    if bit == "1":
                        fill_rect(cx + gx * scale, y + gy * scale,
                                  cx + (gx + 1) * scale, y + (gy + 1) * scale, rgb)
            cx += 4 * scale

    # Background + header bar
    fill_rect(0, 0, w, h, (14, 19, 32))
    fill_rect(0, 0, w, 34, (22, 34, 58))
    fill_rect(0, 34, w, 36, (74, 144, 217))
    draw_text(8, 6, title[:22], (140, 210, 255), scale=2)
    draw_text(8, 21, subtitle[:44], (185, 205, 230), scale=1)

    shown = rows[:6]
    y = 44
    step = 25 if len(shown) <= 6 else 22
    for label, val, max_val, val_txt, color in shown:
        draw_text(8, y, label[:14], (220, 230, 245), scale=1)
        draw_text(132, y, val_txt[:10], (255, 235, 160), scale=1)
        bar_y0, bar_y1 = y + 8, y + 18
        fill_rect(8, bar_y0, 192, bar_y1, (28, 38, 60))
        frac = 0.0 if max_val <= 0 else max(0.0, min(1.0, float(val) / float(max_val)))
        bar_w = int(round(184 * frac))
        if bar_w > 0:
            fill_rect(8, bar_y0, 8 + bar_w, bar_y1, color)
        y += step

    header = f"P6\n{w} {h}\n255\n".encode("ascii")
    return header + bytes(buf)


def publish_graph(title: str, subtitle: str, rows: list[tuple[str, float, float, str, tuple[int, int, int]]],
                  summary_lines: list[str] | None = None) -> bool:
    try:
        ddir = _display_dir()
        if not ddir.is_dir():
            return False
        ppm = render_bar_chart_ppm(title, subtitle, rows)
        txt = "\n".join((summary_lines or [f"{r[0]}: {r[3]}" for r in rows])[:10]) + "\n"
        for name, data in (
            ("diag_graph.ppm", ppm),
            ("diag_graph.txt", txt.encode("utf-8")),
            ("diag_graph.meta", f"{int(time.time())}\n{title[:40]}\n".encode("utf-8")),
        ):
            target = ddir / name
            tmp = ddir / ("." + name + ".tmp")
            tmp.write_bytes(data)
            os.chmod(tmp, 0o644)
            os.replace(tmp, target)
        return True
    except Exception:
        return False


def _maybe_graph(action: str, result: dict) -> bool:
    if not result.get("ok"):
        return False
    if action == "fleet_health":
        peers = result.get("peers") or {}
        rows = []
        for name, info in peers.items():
            ms = float(info.get("ms") or 0.0)
            ok = bool(info.get("reachable"))
            color = (76, 175, 109) if ok else (224, 96, 126)
            rows.append((name[:12], ms, 25.0, f"{ms:.1f}MS" if ok else "DOWN", color))
        return publish_graph("NOOBIA FLEET", "LAN REACHABILITY + RTT", rows)
    if action == "dns_compare":
        res = result.get("resolvers") or {}
        rows = []
        for name, info in res.items():
            ms = float(info.get("ms") or 0.0)
            ok = bool(info.get("ok"))
            color = (74, 144, 217) if ok else (224, 96, 126)
            rows.append((name[:12], ms, 400.0, f"{ms:.0f}MS" if ok else "ERR", color))
        return publish_graph("DNS LATENCY", str(result.get("target", ""))[:30], rows)
    if action == "wifi_link":
        link = result.get("link") or {}
        mtr = result.get("mtr") if isinstance(result.get("mtr"), list) else []
        sig = int(link.get("signal_dbm", -90))
        sig_pct = max(0, min(100, (sig + 95) * 2))
        rows = [
            ("SIGNAL DBM", sig_pct, 100.0, f"{sig}DBM", (76, 175, 109) if sig > -65 else (244, 185, 66)),
        ]
        if mtr:
            avg = float(mtr[-1].get("avg_ms", 0.0))
            best = float(mtr[-1].get("best_ms", 0.0))
            loss = float(mtr[-1].get("loss_pct", 0.0))
            rows.append(("NEXUS BEST", best, 100.0, f"{best:.1f}MS", (74, 144, 217)))
            rows.append(("NEXUS AVG", avg, 150.0, f"{avg:.1f}MS", (244, 185, 66)))
            rows.append(("PKT LOSS", loss, 100.0, f"{loss:.0f}%", (224, 96, 126) if loss > 0 else (76, 175, 109)))
        sub = f"{link.get('ssid', 'WIFI')} {link.get('freq_mhz', '')}MHZ"
        return publish_graph("WIFI DOCTOR", sub, rows)
    if action == "path_trace":
        hops = result.get("hops") if isinstance(result.get("hops"), list) else []
        if not hops:
            return False
        max_ms = max((float(h.get("avg_ms", 1.0)) for h in hops), default=50.0)
        rows = []
        for h in hops[:6]:
            avg = float(h.get("avg_ms", 0.0))
            rows.append((f"H{h.get('hop')} {str(h.get('host', ''))[:10]}", avg, max(10.0, max_ms),
                         f"{avg:.1f}MS", (74, 144, 217)))
        sub = f"{result.get('target', '')} MTU1500={'OK' if result.get('mtu_1500_ok') else 'NO'}"
        return publish_graph("PATH TRACE", sub, rows)
    if action == "deep_body":
        pw = result.get("power") or {}
        st = result.get("storage") or {}
        bat = pw.get("battery") or {}
        zones = pw.get("warm_zones_c") or []
        rows = []
        if "capacity_percent" in bat:
            cap = float(bat["capacity_percent"])
            rows.append(("BATTERY", cap, 100.0, f"{int(cap)}%", (76, 175, 109)))
        for z in zones[:4]:
            tc = float(z.get("temp_c", 0.0))
            col = (224, 96, 126) if tc >= 55 else ((244, 185, 66) if tc >= 45 else (74, 144, 217))
            rows.append((str(z.get("zone", "TEMP"))[:12], tc, 80.0, f"{tc:.1f}C", col))
        rfs = st.get("root_fs") or {}
        if "used_pct" in rfs:
            used = float(rfs["used_pct"])
            rows.append(("DISK USED", used, 100.0, f"{used:.1f}%", (160, 130, 230)))
        ufs = (st.get("ufs_health") or {}).get("life_time_estimation_a", "?")
        return publish_graph("BODY DOCTOR", f"UFS WEAR {ufs}", rows)
    return False


def _load_mod(name: str):
    import importlib
    for cand in (f"_{name}", name):
        try:
            return importlib.import_module(cand)
        except ModuleNotFoundError:
            continue
    raise ModuleNotFoundError(name)


def dispatch(req: dict) -> dict:
    # Lazy-import helper modules (_*.py on Lynx so ToolRegistry exposes only lynx_diagnostics)
    action = str(req.get("action") or "").strip()
    show_graph = req.get("show_graph", False) is True

    if action in ("wifi_link", "lan_speed", "neighbors"):
        res = _load_mod("net_doctor").dispatch(req)
    elif action in ("public_ip", "rdap", "dns_compare", "path_trace", "tls_inspect", "ntp_and_portal", "fleet_health"):
        res = _load_mod("internet_doctor").dispatch(req)
    elif action == "deep_body":
        res = _load_mod("body_doctor").dispatch({"action": "full"})
        res["action"] = "deep_body"
    elif action == "peripherals":
        res = _load_mod("hardware_probes").dispatch({"action": "all"})
        res["action"] = "peripherals"
    elif action in ("net_security", "traffic", "service_discovery", "net_history"):
        rni = _load_mod("rose_net_intel")
        iface = str(req.get("iface") or "wlan0").strip() or "wlan0"
        if action == "net_security":
            res = rni.action_net_security(iface=iface)
        elif action == "traffic":
            res = rni.action_traffic()
        elif action == "service_discovery":
            res = rni.action_service_discovery()
        else:
            res = rni.action_net_history(iface=iface)
    else:
        return {"ok": False, "error": f"unknown action {action!r}"}

    if show_graph and _maybe_graph(action, res):
        res["graph_shown_s"] = POPUP_DURATION_S
    return res


def main() -> int:
    try:
        raw = sys.stdin.read().strip()
        req = json.loads(raw) if raw else {}
        if not isinstance(req, dict):
            raise ValueError("input must be a JSON object")
        out = dispatch(req)
    except Exception as exc:
        out = {"ok": False, "error": str(exc)}
    sys.stdout.write(json.dumps(out, ensure_ascii=False) + "\n")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
