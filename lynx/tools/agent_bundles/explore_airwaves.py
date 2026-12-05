#!/usr/bin/env python3
# NOOBIA_TOOL: {"description":"Explore the airwaves around you in one go: Wi-Fi, signal strengths, the spectrum and your wind-chime neighbours, network health, Bluetooth, your cellular line and SIM, GPS, NFC and your own security check. Runs the parts together and returns one digest; deeper scans (LAN sweep, Wi-Fi recon, BLE scan, device discovery, cell recon, sniffing your own air traffic in the background) are extra parts you can ask for. Read-only; stays inside Noobia's LAN.","parameters":{"type":"object","properties":{"parts":{"type":"array","items":{"type":"string","enum":["air_traffic","ble_scan","bluetooth","cell_recon","cellular","discover","dns_audit","doctor","five_g_bands","gps","lan_sweep","mobile_data","net_ifaces","net_stats","nfc","radios","rssi","security","sim","spectrum","wifi","wifi_recon","all"]},"description":"Which parts to run (default: wifi, rssi, spectrum, net_stats, net_ifaces, bluetooth, cellular, mobile_data, sim, gps, nfc, security). 'all' runs every part."}},"required":[],"additionalProperties":false},"timeout":62}
"""Lynx bundle tool explore_airwaves (Gwyn, 2026-12-05). Runs its parts in parallel; see _lynx_bundle.py."""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _lynx_bundle import main  # noqa: E402

PARTS = {
    "wifi": [
        "lynx_wifi_status",
        {},
        8
    ],
    "rssi": [
        "read_rssi",
        {},
        5
    ],
    "spectrum": [
        "read_spectrum",
        {
            "action": "snapshot"
        },
        8
    ],
    "net_stats": [
        "lynx_netintel",
        {
            "action": "stats"
        },
        30
    ],
    "net_ifaces": [
        "lynx_net_diag",
        {
            "action": "net-ifaces"
        },
        20
    ],
    "bluetooth": [
        "lynx_bluetooth_status",
        {},
        10
    ],
    "cellular": [
        "lynx_cellular_diag",
        {
            "action": "modem-status"
        },
        18
    ],
    "mobile_data": [
        "lynx_cellular_diag",
        {
            "action": "ccmni-stats"
        },
        18
    ],
    "sim": [
        "lynx_sim_status",
        {},
        8
    ],
    "gps": [
        "lynx_gps_status",
        {},
        10
    ],
    "nfc": [
        "lynx_nfc_status",
        {},
        5
    ],
    "security": [
        "lynx_security_status",
        {},
        20
    ],
    "radios": [
        "lynx_netintel",
        {
            "action": "radios"
        },
        30
    ],
    "doctor": [
        "lynx_netintel",
        {
            "action": "doctor"
        },
        30
    ],
    "discover": [
        "lynx_netintel",
        {
            "action": "discover"
        },
        30
    ],
    "ble_scan": [
        "lynx_netintel",
        {
            "action": "ble-scan",
            "seconds": 8
        },
        30
    ],
    "lan_sweep": [
        "lynx_net_diag",
        {
            "action": "lan-sweep"
        },
        20
    ],
    "wifi_recon": [
        "lynx_net_diag",
        {
            "action": "wifi-recon"
        },
        20
    ],
    "dns_audit": [
        "lynx_net_diag",
        {
            "action": "dns-audit"
        },
        20
    ],
    "cell_recon": [
        "lynx_cellular_diag",
        {
            "action": "cell-recon"
        },
        18
    ],
    "five_g_bands": [
        "lynx_cellular_diag",
        {
            "action": "5g-bands"
        },
        18
    ],
    "air_traffic": [
        "capture_air_traffic",
        {
            "seconds": 30,
            "fork": True
        },
        15
    ]
}
PARTS = {k: (v[0], v[1], v[2]) for k, v in PARTS.items()}
DEFAULT = ["wifi", "rssi", "spectrum", "net_stats", "net_ifaces", "bluetooth", "cellular", "mobile_data", "sim", "gps", "nfc", "security"]

if __name__ == "__main__":
    sys.exit(main("explore_airwaves", PARTS, DEFAULT))
