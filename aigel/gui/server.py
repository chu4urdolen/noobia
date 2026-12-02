#!/usr/bin/env python3
"""Noob Senses & Tools GUI - Unified Senses DB Editor, Services & Tools Management.

Part of Aigel's diagnostics suite for Noobia.
Provides an interactive web GUI and REST API to:
1. View, add, edit, delete, and test Senses DB patterns across any Noob (Lynx, Iris, Rose, Lolth, Nexus).
2. Inspect and monitor sensory services (OpenRC on Lynx, systemd on Nexus, NRP on ESP32).
3. Browse and audit available tools, intuitive aliases, and schemas for each Noob.

Zero external dependencies - runs on standard Python 3.
"""

from __future__ import annotations

import argparse
import copy
import json
import os
from pathlib import Path
import re
import socket
import subprocess
import sys
import threading
import time
from http import HTTPStatus
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from urllib.parse import parse_qs, urlparse

ROOT = Path(os.environ.get("NOOBIA", "/noobia"))
AIGEL_DIR = ROOT / "aigel"
GUI_DIR = AIGEL_DIR / "gui"
STATIC_DIR = GUI_DIR / "static"

if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

try:
    from common.autonomy.config import (
        TriggerConfig,
        extract_trigger_config,
        get_default_autonomy_config,
        load_autonomy_config,
        save_autonomy_config,
        update_trigger_config,
        validate_autonomy_config,
        load_event_priorities,
        save_event_priorities,
        get_event_priorities_dict,
    )
except ImportError:
    pass

# Fallback local pattern paths
NOOB_CONFIGS = {
    "lynx": {
        "name": "Lynx",
        "title": "OnePlus Nord 3 (Native Alpine Linux)",
        "icon": "📱",
        "host": None,  # from the contact book (_apply_contact_book)
        "ssh_host": "lynx",
        "remote_pattern_file": "/var/lib/noobia/autonomy/patterns.json",
        "remote_priority_file": "/var/lib/noobia/autonomy/priority_map.json",
        "remote_config_file": "/etc/noobia/autonomy.json",
        "local_pattern_file": ROOT / "lynx/autonomy/patterns-lynx.json",
        "tools_dirs": [ROOT / "lynx/tools/local_calls", ROOT / "lynx/tools/agent-tools"],
        "services": [
            {"id": "lynx-senses", "name": "Sensory Supervisor", "subsystem": "Multisense", "cadence": "1-30s", "desc": "Coordinates touch, motion, light, proximity, hearing, wifi, power loops"},
            {"id": "lynx-camera-sense", "name": "Camera Vision Loop", "subsystem": "Vision", "cadence": "~70s", "desc": "Alternates wide/macro rear and front camera object recognition via Florence-2/YOLO"},
            {"id": "noobia-autonomyd", "name": "Autonomy Daemon", "subsystem": "Autonomy", "cadence": "1s", "desc": "Sensory chunking, sum-20 priority trigger, pattern matching & delivery"},
            {"id": "lynx-agent-worker", "name": "Agent Queue Worker", "subsystem": "Mind", "cadence": "Event-driven", "desc": "Picks up sensory chunks & chat jobs for local LLM reflex execution"},
            {"id": "lynx-display", "name": "Portrait Touchscreen UI", "subsystem": "Display", "cadence": "120Hz DRM", "desc": "4-button portrait display, chat history, sensory debug pane & hearing toggle"},
            {"id": "lynx-cellular", "name": "5G Modem & Data", "subsystem": "Radios", "cadence": "Continuous", "desc": "MediaTek M80 5G baseband, ccmni packet routing & SIM telemetry"},
            {"id": "lynx-debug-helper", "name": "Debug Stream Daemon", "subsystem": "Telemetry", "cadence": "Continuous", "desc": "Streams raw and translated sensory logs to debug pane in RAM"}
        ]
    },
    "iris": {
        "name": "Iris",
        "title": "ESP32-S3 Camera Noob",
        "icon": "📷",
        "host": None,  # from the contact book (_apply_contact_book)
        "ssh_host": None,
        "local_pattern_file": None,
        "tools_dirs": [ROOT / "iris/tools"],
        "services": [
            {"id": "iris_camera", "name": "Camera Sensor", "subsystem": "Vision", "cadence": "On-demand", "desc": "OV2640 / OV5640 RGB Bayer / JPEG sensor capture"},
            {"id": "iris_nrp", "name": "NRP/1 RPC Gateway", "subsystem": "Core", "cadence": "Continuous", "desc": "Binary RPC over TCP 4243 for camera, LEDs, and diagnostics"},
            {"id": "iris_mic", "name": "Acoustic Level", "subsystem": "Audio", "cadence": "Sampled", "desc": "Analog MEMS microphone envelope sampling"}
        ]
    },
    "rose": {
        "name": "Rose",
        "title": "Rose Station (Syra)",
        "icon": "🌹",
        "host": None,  # from the contact book (_apply_contact_book)
        "ssh_host": "rose",
        "local_pattern_file": None,
        "tools_dirs": [ROOT / "rose/calls", ROOT / "rose_tools"],
        "services": [
            {"id": "rose_chatbot", "name": "Rose Chatbot Core", "subsystem": "Mind", "cadence": "Continuous", "desc": "Priestess dialogue, memory & Singularity choreography"},
            {"id": "rose_camera", "name": "Vision Stream", "subsystem": "Vision", "cadence": "Continuous", "desc": "Living room environmental camera stream"},
            {"id": "rose_hue", "name": "Philips Hue Controller", "subsystem": "Lighting", "cadence": "Event-driven", "desc": "Dynamic lighting patterns & ambiance"}
        ]
    },
    "bee": {
        "name": "Bee",
        "title": "Edge / Micro Noob",
        "icon": "🐝",
        "host": None,  # from the contact book (_apply_contact_book)
        "ssh_host": None,
        "local_pattern_file": None,
        "tools_dirs": [ROOT / "common/bin"],
        "services": [
            {"id": "bee_sensor", "name": "Telemetry Sensor", "subsystem": "Sensory", "cadence": "Sampled", "desc": "Environmental observation loop"},
            {"id": "bee_autonomy", "name": "Bee Autonomy Harness", "subsystem": "Autonomy", "cadence": "Continuous", "desc": "Compact edge autonomy loop"}
        ]
    },
    "lolth": {
        "name": "Lolth",
        "title": "LAFVIN Spiderbot",
        "icon": "🕷️",
        "host": None,  # from the contact book (_apply_contact_book)
        "ssh_host": None,
        "local_pattern_file": None,
        "tools_dirs": [ROOT / "lolth/tools"],
        "services": [
            {"id": "lolth_distance", "name": "Ultrasonic Rangefinder", "subsystem": "Proximity", "cadence": "50ms", "desc": "HC-SR04 forward distance obstacle sensing"},
            {"id": "lolth_servos", "name": "12-DOF Servo Matrix", "subsystem": "Motion", "cadence": "Hardware PWM", "desc": "Leg kinematic gait coordinates & calibration"},
            {"id": "lolth_actions", "name": "Locomotion Engine", "subsystem": "Locomotion", "cadence": "Interactive", "desc": "Walking, crawling, stepping, and spider pose routines"}
        ]
    },
    "nexus": {
        "name": "Nexus / Aigel",
        "title": "Nexus Central Workshop",
        "icon": "🧠",
        "host": "localhost",
        "ssh_host": None,
        "local_pattern_file": ROOT / "aigel/service/patterns.json" if (ROOT / "aigel/service/patterns.json").is_file() else ROOT / "lynx/autonomy/patterns-lynx.json",
        "tools_dirs": [ROOT / "common/bin", ROOT / "aigel/tools"],
        "services": [
            {"id": "nexus_hear", "name": "Nexus Hearing Service", "subsystem": "Audio AI", "cadence": "8 threads, port 5052", "desc": "AudioSet AST sound classifier + Whisper speech-to-text on CPU"},
            {"id": "nexus_detect", "name": "Nexus Vision Service", "subsystem": "Vision AI", "cadence": "Ports 5050/5051", "desc": "YOLO11x object detector + Florence-2 scene captioning"},
            {"id": "aigel_intake", "name": "Aigel Autonomy Intake", "subsystem": "Autonomy", "cadence": "Port 112", "desc": "Intake chunk evaluator, dossier logger & bedside nurse web page"},
            {"id": "nexus_autonomy", "name": "Nexus Autonomy Heartbeat", "subsystem": "Liveness", "cadence": "300s", "desc": "Local perception pulse and health stream"},
            {"id": "gpu_monitor", "name": "RTX 5090 Monitor", "subsystem": "Hardware", "cadence": "15s", "desc": "Ollama VRAM allocation, 400W power cap & thermal watchdog"},
            {"id": "cpu_report", "name": "CPU Diagnostics", "subsystem": "Diagnostics", "cadence": "60s", "desc": "Per-core load & task tracker for Ryzen 5 5600G"}
        ]
    }
}


def _apply_contact_book() -> None:
    """Addresses come from Noobia's one contact book (common/CONTACT-BOOK.md),
    never from this file: each Noob's host is its contact-book IP (None when
    the book has none yet), plus the TCP ports a presence check may knock on."""
    sys.path.insert(0, str(ROOT / "common/tools"))
    try:
        import contact_book
        book = contact_book.read()
    except Exception:  # noqa: BLE001 - keep serving with no addresses
        book = {"inhabitants": [], "machines": []}
    entries = {e["name"].lower(): e for e in book["inhabitants"] + book["machines"]}
    for noob_id, conf in NOOB_CONFIGS.items():
        if conf.get("host") in ("localhost", "127.0.0.1"):
            continue
        entry = entries.get(noob_id)
        conf["host"] = entry["ip"] if entry and entry.get("ip") else None
        conf["probe_ports"] = entry.get("ports", []) if entry else []


_apply_contact_book()


def run_cmd(cmd: list[str], timeout: float = 6.0) -> tuple[int, str, str]:
    """Run command with timeout and return (returncode, stdout, stderr)."""
    try:
        res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout)
        return res.returncode, res.stdout, res.stderr
    except subprocess.TimeoutExpired:
        return -1, "", "Command timed out"
    except Exception as exc:
        return -1, "", str(exc)


def check_host_ping(host: str | None) -> bool:
    """Is the host up? Ping, then the contact book's probe ports (Lynx drops ping)."""
    if not host:
        return False
    if host in ("localhost", "127.0.0.1"):
        return True
    code, _, _ = run_cmd(["ping", "-c", "1", "-W", "1", host], timeout=1.5)
    if code == 0:
        return True
    ports = next((c.get("probe_ports", []) for c in NOOB_CONFIGS.values() if c.get("host") == host), [])
    for port in ports:
        try:
            with socket.create_connection((host, port), timeout=0.6):
                return True
        except OSError:
            continue
    return False


def get_lynx_patterns() -> dict:
    """Fetch live patterns from Lynx, with fallback to local repo copy."""
    code, out, _ = run_cmd(["ssh", "-o", "ConnectTimeout=2", "lynx", "cat /var/lib/noobia/autonomy/patterns.json"], timeout=4.0)
    if code == 0 and out.strip():
        try:
            return json.loads(out)
        except json.JSONDecodeError:
            pass
    # Fallback to local repo
    local_p = NOOB_CONFIGS["lynx"]["local_pattern_file"]
    if local_p and local_p.is_file():
        try:
            return json.loads(local_p.read_text(encoding="utf-8"))
        except Exception:
            pass
    return {"store": [], "active": [], "capacity": 200}


def save_lynx_patterns(data: dict) -> tuple[bool, str]:
    """Save patterns: validates, writes local repo file, and pushes to Lynx over SSH."""
    if not isinstance(data, dict) or "store" not in data:
        return False, "Data must be a dictionary with a 'store' list"

    raw_json = json.dumps(data, indent=2) + "\n"

    # 1. Save local repo copy
    local_p = NOOB_CONFIGS["lynx"]["local_pattern_file"]
    if local_p:
        try:
            local_p.parent.mkdir(parents=True, exist_ok=True)
            # Create timestamped backup
            if local_p.is_file():
                bak = local_p.with_suffix(f".bak-{int(time.time())}")
                bak.write_bytes(local_p.read_bytes())
            local_p.write_text(raw_json, encoding="utf-8")
        except Exception as exc:
            return False, f"Failed writing local repo file: {exc}"

    # 2. Push to Lynx if online
    if check_host_ping(NOOB_CONFIGS["lynx"]["host"]):
        ssh_cmd = "cat > /var/lib/noobia/autonomy/patterns.json.tmp && mv /var/lib/noobia/autonomy/patterns.json.tmp /var/lib/noobia/autonomy/patterns.json"
        try:
            p = subprocess.Popen(["ssh", "lynx", ssh_cmd], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
            stdout, stderr = p.communicate(input=raw_json, timeout=5.0)
            if p.returncode != 0:
                return False, f"Pushed to local file, but remote Lynx update failed: {stderr}"
        except Exception as exc:
            return True, f"Saved to local repository (remote sync skipped: {exc})"

    return True, "Patterns saved and synchronized successfully"


def test_pattern_match(pattern: dict, line: str) -> dict:
    """Test a pattern against a raw sense line."""
    line = line.strip()
    if not line:
        return {"matched": False, "error": "Empty test line"}

    match_spec = pattern.get("match", {})
    template = pattern.get("template", pattern.get("message", ""))
    regex_str = pattern.get("regex")

    # Parse sense line: "NOOBIA P<p> <sense> <event> [k=v ...] [| text]"
    parsed = {}
    m = re.match(r"^NOOBIA\s+P(?P<p>\d+)\s+(?P<sense>[a-zA-Z0-9_.-]+)\s+(?P<event>[a-zA-Z0-9_.-]+)(?:\s+(?P<rest>.*))?$", line)
    if not m:
        return {"matched": False, "error": "Line does not match NOOBIA P<n> <sense> <event> format"}

    parsed["p"] = int(m.group("p"))
    parsed["sense"] = m.group("sense")
    parsed["event"] = m.group("event")
    rest = m.group("rest") or ""

    fields = {}
    human_text = ""
    if "|" in rest:
        f_part, human_text = rest.split("|", 1)
        human_text = human_text.strip()
    else:
        f_part = rest

    for token in f_part.strip().split():
        if "=" in token:
            k, v = token.split("=", 1)
            fields[k] = v

    parsed["fields"] = fields
    parsed["text"] = human_text

    # Check match criteria
    for k, v in match_spec.items():
        if parsed.get(k) != v and fields.get(k) != str(v):
            return {
                "matched": False,
                "reason": f"Field '{k}' expected '{v}', but got '{parsed.get(k) or fields.get(k)}'",
                "parsed": parsed
            }

    # Match regex if present
    extracted_groups = dict(fields)
    if human_text:
        extracted_groups["text"] = human_text
        extracted_groups["said"] = human_text
        extracted_groups["what"] = human_text

    if regex_str:
        try:
            reg = re.compile(regex_str)
            reg_match = reg.search(line)
            if not reg_match:
                return {
                    "matched": False,
                    "reason": f"Line matched sense & event, but failed regex: {regex_str}",
                    "parsed": parsed
                }
            extracted_groups.update(reg_match.groupdict())
        except re.error as e:
            return {"matched": False, "error": f"Invalid regex in pattern: {e}"}

    # Format template
    rendered = template
    for gk, gv in extracted_groups.items():
        rendered = rendered.replace(f"{{{gk}}}", str(gv))

    return {
        "matched": True,
        "extracted_groups": extracted_groups,
        "rendered_message": rendered,
        "parsed": parsed
    }


def scan_tools(noob_id: str) -> list[dict]:
    """Scan tools for a Noob."""
    conf = NOOB_CONFIGS.get(noob_id, {})
    tools = []
    seen = set()

    for d in conf.get("tools_dirs", []):
        if not d or not d.is_dir():
            continue
        for f in sorted(d.glob("*.json")):
            stem = f.stem
            if stem in seen:
                continue
            seen.add(stem)
            try:
                data = json.loads(f.read_text(encoding="utf-8"))
                name = data.get("name", stem)
                desc = data.get("description", "")
                schema = data.get("inputSchema", {})
                timeout = data.get("timeout", 15)
                # Determine mode: SENSE reflex vs CHAT
                is_sense = name in (
                    "speak", "lynx_speech", "take_photo", "lynx_camera_photo",
                    "turn_on_flashlight", "lynx_flashlight_pulse", "vibrate", "lynx_haptic_pulse",
                    "play_sound", "lynx_media_play", "set_display_pose", "lynx_display_pose",
                    "save_memory_note", "lynx_note"
                )
                tools.append({
                    "name": name,
                    "stem": stem,
                    "description": desc,
                    "timeout_s": timeout,
                    "is_sense": is_sense,
                    "schema": schema,
                    "properties": list((schema.get("properties") or {}).keys()),
                    "required": schema.get("required", [])
                })
            except Exception:
                continue

    return sorted(tools, key=lambda t: (not t["is_sense"], t["name"]))


def get_services_status(noob_id: str) -> list[dict]:
    """Fetch live service status for a Noob."""
    conf = NOOB_CONFIGS.get(noob_id, {})
    services = copy.deepcopy(conf.get("services", []))

    if noob_id == "lynx":
        online = check_host_ping(NOOB_CONFIGS["lynx"]["host"])
        if not online:
            for s in services:
                s["status"] = "offline"
                s["details"] = "Host unreachable via ping"
            return services

        code, out, _ = run_cmd(["ssh", "-o", "ConnectTimeout=2", "lynx", "rc-status default"], timeout=3.5)
        status_map = {}
        if code == 0:
            for line in out.splitlines():
                m = re.search(r"^\s*([a-zA-Z0-9_-]+)\s+\[\s*([^\]]+)\]", line)
                if m:
                    s_name = m.group(1)
                    status_str = m.group(2).strip()
                    status_map[s_name] = status_str

        for s in services:
            sid = s["id"]
            stat = status_map.get(sid, "unknown")
            s["status"] = "running" if "started" in stat else ("stopped" if "stopped" in stat else stat)
            s["raw_state"] = stat

    elif noob_id == "nexus":
        for s in services:
            sid = s["id"]
            code, out, _ = run_cmd(["systemctl", "is-active", f"{sid}.service"], timeout=1.5)
            stat = out.strip() if code == 0 else "inactive"
            s["status"] = "running" if stat == "active" else stat
            s["raw_state"] = stat
    else:
        # Iris, Rose, Lolth
        online = check_host_ping(conf.get("host", ""))
        for s in services:
            s["status"] = "online" if online else "standby"
            s["details"] = f"Network endpoint {conf.get('host')}"

    return services


LYNX_NOOB_JSON = "/etc/noobia/noob.json"
LYNX_LEGACY_AUTONOMY = "/etc/noobia/autonomy.json"


def read_lynx_noob_json() -> dict | None:
    code, out, _ = run_cmd(["ssh", "lynx", f"cat {LYNX_NOOB_JSON}"], timeout=4.0)
    try:
        data = json.loads(out) if code == 0 and out.strip() else None
    except ValueError:
        return None
    return data if isinstance(data, dict) else None


def read_lynx_autonomy() -> dict | None:
    """Lynx's autonomy settings in autonomyd's shape, read live (None if she is unreachable)."""
    from common.autonomy.noob import Noob
    data = read_lynx_noob_json()
    if data and data.get("version") == 2:
        return Noob.from_v2(data, source=f"lynx:{LYNX_NOOB_JSON}").autonomy_config()
    code, out, _ = run_cmd(["ssh", "lynx", f"cat {LYNX_LEGACY_AUTONOMY}"], timeout=4.0)
    try:
        return json.loads(out) if code == 0 and out.strip() else None
    except ValueError:
        return None


def write_lynx_autonomy(new_cfg: dict) -> tuple[bool, str]:
    """Write new autonomy settings into Lynx's one noob.json (backup kept), or autonomy.json on v1."""
    from common.autonomy.noob import Noob
    data = read_lynx_noob_json()
    if data and data.get("version") == 2:
        target, body = LYNX_NOOB_JSON, json.dumps(Noob.with_autonomy(data, new_cfg), indent=2)
    else:
        target, body = LYNX_LEGACY_AUTONOMY, json.dumps(new_cfg, indent=2)
    code, _, err = run_cmd([
        "ssh", "lynx",
        f"set -e; cp -p {target} {target}.bak.$(date +%s); cat > {target}.new << 'EOF'\n{body}\nEOF\n"
        f"chmod $(stat -c %a {target}) {target}.new; "  # BusyBox: no chmod --reference
        f"mv {target}.new {target}"
    ], timeout=8.0)
    return code == 0, err


def get_autonomy_config_for_noob(noob_id: str) -> dict:
    """Retrieve full autonomy config and extracted triggers for a given Noob."""
    noob_id = noob_id.lower()
    raw_cfg = None

    if noob_id == "lynx":
        # Live from Lynx: her one noob.json (version 2), else the older autonomy.json
        raw_cfg = read_lynx_autonomy()
        if raw_cfg is not None:
            save_autonomy_config("lynx", raw_cfg)  # offline mirror only; Lynx holds the truth

    if raw_cfg is None:
        raw_cfg = load_autonomy_config(noob_id)

    triggers = extract_trigger_config(raw_cfg)
    return {
        "ok": True,
        "noob": noob_id,
        "config": raw_cfg,
        "triggers": triggers,
    }


def save_autonomy_config_for_noob(noob_id: str, updates: dict, restart_service: bool = False) -> dict:
    """Validate, update, and persist autonomy configuration for a given Noob."""
    noob_id = noob_id.lower()
    current = load_autonomy_config(noob_id)

    if "config" in updates and isinstance(updates["config"], dict):
        new_cfg = updates["config"]
    else:
        new_cfg = update_trigger_config(current, updates)

    ok, errors = validate_autonomy_config(new_cfg)
    if not ok:
        return {"ok": False, "errors": errors}

    save_autonomy_config(noob_id, new_cfg)

    restarted = False
    if noob_id == "lynx":
        ok, err = write_lynx_autonomy(new_cfg)
        if not ok:
            return {"ok": False, "error": f"Failed syncing to Lynx: {err}"}

        if restart_service:
            rcode, rout, rerr = run_cmd(["ssh", "lynx", "rc-service noobia-autonomyd restart"], timeout=10.0)
            restarted = (rcode == 0)

    return {
        "ok": True,
        "noob": noob_id,
        "config": new_cfg,
        "triggers": extract_trigger_config(new_cfg),
        "restarted": restarted,
    }


def scan_codebase_sensory_events(noob_id: str) -> dict[str, dict]:
    """Dynamically scan senses code across the repository for emitted sensory events."""
    noob_id = noob_id.lower()
    search_dirs = []

    target_dir = ROOT / noob_id / "senses"
    if target_dir.is_dir():
        search_dirs.append(target_dir)

    common_dir = ROOT / "common" / "autonomy"
    if common_dir.is_dir():
        search_dirs.append(common_dir)

    p1 = re.compile(r'emit_event\s*\(\s*[^,]+,\s*(?P<p>\d+|[a-zA-Z0-9_]+),\s*[\'\"](?P<s>[a-zA-Z0-9_-]+)[\'\"]\s*,\s*[\'\"](?P<e>[a-zA-Z0-9_.-]+)[\'\"]')
    p2 = re.compile(r'emit_sense\s*\(\s*[\'\"](?P<s>[a-zA-Z0-9_-]+)[\'\"]\s*,\s*[\'\"](?P<e>[a-zA-Z0-9_.-]+)[\'\"]')
    p3 = re.compile(r'NOOBIA\s+P(?P<p>\d+)\s+(?P<s>[a-zA-Z0-9_-]+)\s+(?P<e>[a-zA-Z0-9_.-]+)')

    results = {}
    for base in search_dirs:
        for f in base.rglob("*.py"):
            if "test" in f.name:
                continue
            try:
                txt = f.read_text(encoding="utf-8", errors="ignore")
                for m in p1.finditer(txt):
                    s, e = m.group("s").strip().lower(), m.group("e").strip().lower()
                    if s and e:
                        raw_p = m.group("p")
                        prio = int(raw_p) if raw_p.isdigit() else (0 if "sample" in e else 5)
                        k = f"{s}.{e}"
                        results[k] = {
                            "sense": s,
                            "event": e,
                            "priority": prio,
                            "description": f"Emitted in {f.stem}.py",
                            "source": "code"
                        }
                for m in p2.finditer(txt):
                    s, e = m.group("s").strip().lower(), m.group("e").strip().lower()
                    if s and e:
                        k = f"{s}.{e}"
                        prio = 0 if "sample" in e else 5
                        if k not in results:
                            results[k] = {
                                "sense": s,
                                "event": e,
                                "priority": prio,
                                "description": f"Emitted in {f.stem}.py",
                                "source": "code"
                            }
                for m in p3.finditer(txt):
                    s, e = m.group("s").strip().lower(), m.group("e").strip().lower()
                    if s and e:
                        k = f"{s}.{e}"
                        prio = int(m.group("p"))
                        if k not in results:
                            results[k] = {
                                "sense": s,
                                "event": e,
                                "priority": prio,
                                "description": f"Defined in {f.stem}.py",
                                "source": "code"
                            }
            except Exception:
                pass

    return results


def _clean_desc(desc: str) -> str:
    if not desc:
        return ""
    if "{" in desc and "}" in desc:
        desc = re.sub(r"\{[a-z_][a-z0-9_]*\*?\}", "", desc)
        desc = desc.replace(" ()", "").replace("  ", " ").strip()
    desc = re.sub(r"\bLynx checked its\b", "You checked your", desc)
    desc = re.sub(r"\bLynx\b", "You", desc)
    return desc


def get_event_priorities_for_noob(noob_id: str) -> dict:
    """Dynamically generate the event priorities list directly from Senses DB and sensor code."""
    noob_id = noob_id.lower()

    # 1. Load saved user priority overrides
    saved_map = {}
    version = 1
    if noob_id == "lynx":
        code, out, _ = run_cmd(["ssh", "-o", "ConnectTimeout=2", "lynx", "cat /var/lib/noobia/autonomy/event_priorities.json 2>/dev/null || cat /etc/noobia/event_priorities.json 2>/dev/null"], timeout=3.5)
        if code == 0 and out.strip():
            try:
                data = json.loads(out)
                version = data.get("version", 1)
                for ev in data.get("events", []):
                    if isinstance(ev, dict) and ev.get("sense") and ev.get("event"):
                        saved_map[f"{ev['sense'].lower()}.{ev['event'].lower()}"] = ev
            except Exception:
                pass

    if not saved_map:
        local_data = load_event_priorities(noob_id)
        version = local_data.get("version", 1)
        for ev in local_data.get("events", []):
            if isinstance(ev, dict) and ev.get("sense") and ev.get("event"):
                saved_map[f"{ev['sense'].lower()}.{ev['event'].lower()}"] = ev

    catalog = {}  # key -> dict

    # 2. Dynamic generation from Senses DB (patterns.json)
    if noob_id == "lynx":
        try:
            pat_data = get_lynx_patterns()
            for p in pat_data.get("store", []):
                m = p.get("match", {})
                s = str(m.get("sense", "")).strip().lower()
                ev = str(m.get("event", "")).strip().lower()
                if not s or not ev:
                    continue
                k = f"{s}.{ev}"
                desc = p.get("description") or ""
                if not desc:
                    cand = _clean_desc(p.get("template") or "")
                    desc = cand if cand else (p.get("message") or f"Pattern: {p.get('id', '')}")
                desc = _clean_desc(desc)
                default_p = p.get("priority", 0 if "sample" in ev else (20 if p.get("to_noob") else 5))
                catalog[k] = {
                    "sense": s,
                    "event": ev,
                    "priority": default_p,
                    "default_priority": default_p,
                    "description": desc,
                    "sources": ["db"],
                    "pattern_id": p.get("id")
                }
        except Exception:
            pass

    # 3. Dynamic generation from Codebase sensors
    code_events = scan_codebase_sensory_events(noob_id)
    for k, ce in code_events.items():
        if k in catalog:
            if "code" not in catalog[k]["sources"]:
                catalog[k]["sources"].append("code")
        else:
            catalog[k] = {
                "sense": ce["sense"],
                "event": ce["event"],
                "priority": ce["priority"],
                "default_priority": ce["priority"],
                "description": ce["description"],
                "sources": ["code"]
            }

    # 4. Dynamic inclusion from Live Sensory Stream buffer
    with _STREAM_LOCK:
        cached_data = _STREAM_CACHE.get("data")
        if cached_data and isinstance(cached_data, dict):
            for line_item in cached_data.get("lines", []):
                s = str(line_item.get("sense", "")).strip().lower()
                ev = str(line_item.get("event", "")).strip().lower()
                if s and ev:
                    k = f"{s}.{ev}"
                    if k in catalog:
                        if "live" not in catalog[k]["sources"]:
                            catalog[k]["sources"].append("live")
                    else:
                        prio = line_item.get("prio") if line_item.get("prio") is not None else (0 if "sample" in ev else 5)
                        catalog[k] = {
                            "sense": s,
                            "event": ev,
                            "priority": prio,
                            "default_priority": prio,
                            "description": line_item.get("description") or "Observed in live sensory stream",
                            "sources": ["live"]
                        }

    # 5. Overlay saved user priority overrides
    for k, saved_ev in saved_map.items():
        if k in catalog:
            catalog[k]["priority"] = saved_ev.get("priority", catalog[k]["priority"])
            if saved_ev.get("description") and not catalog[k].get("pattern_id"):
                catalog[k]["description"] = _clean_desc(saved_ev["description"])
        else:
            catalog[k] = {
                "sense": saved_ev["sense"].lower(),
                "event": saved_ev["event"].lower(),
                "priority": saved_ev.get("priority", 1),
                "default_priority": saved_ev.get("default_priority", saved_ev.get("priority", 1)),
                "description": _clean_desc(saved_ev.get("description", "")),
                "sources": ["config"]
            }

    # Sort events by sense, event
    sorted_events = sorted(catalog.values(), key=lambda x: (x.get("sense", ""), x.get("event", "")))
    return {
        "ok": True,
        "noob": noob_id,
        "version": version,
        "count": len(sorted_events),
        "db_count": len([e for e in sorted_events if "db" in e.get("sources", [])]),
        "code_count": len([e for e in sorted_events if "code" in e.get("sources", [])]),
        "live_count": len([e for e in sorted_events if "live" in e.get("sources", [])]),
        "events": sorted_events
    }


def save_event_priorities_for_noob(noob_id: str, events: list[dict], restart_service: bool = False) -> dict:
    """Validate, persist, and deploy event priorities for a given Noob."""
    noob_id = noob_id.lower()
    cleaned = []
    for ev in events:
        if not isinstance(ev, dict):
            continue
        sense = str(ev.get("sense", "")).strip().lower()
        event = str(ev.get("event", "")).strip().lower()
        if not sense or not event:
            continue
        try:
            priority = int(ev.get("priority", 1))
            if priority < 0 or priority > 99:
                priority = 1
        except (ValueError, TypeError):
            priority = 1
        cleaned.append({
            "sense": sense,
            "event": event,
            "priority": priority,
            "description": str(ev.get("description", "")).strip(),
            "default_priority": int(ev.get("default_priority", priority))
        })

    payload = {"version": 1, "events": cleaned}
    save_event_priorities(noob_id, payload)

    restarted = False
    if noob_id == "lynx":
        json_str = json.dumps(payload, indent=2)
        cmd = (
            "mkdir -p /var/lib/noobia/autonomy /etc/noobia; "
            f"cat << 'EOF' > /var/lib/noobia/autonomy/event_priorities.json\n{json_str}\nEOF\n"
            "cp /var/lib/noobia/autonomy/event_priorities.json /etc/noobia/event_priorities.json; "
        )
        if restart_service:
            cmd += "rc-service lynx-senses restart; rc-service noobia-autonomyd restart; "
        code, out, err = run_cmd(["ssh", "lynx", cmd], timeout=10.0)
        restarted = (code == 0 and restart_service)

        # Also sync priority into Senses DB (patterns.json) on Lynx
        try:
            pat_data = get_lynx_patterns()
            store = pat_data.get("store", [])
            prio_map = {f"{e['sense']}.{e['event']}": e["priority"] for e in cleaned}
            updated_pats = 0
            for p in store:
                m = p.get("match", {})
                k = f"{str(m.get('sense','')).lower()}.{str(m.get('event','')).lower()}"
                if k in prio_map:
                    p["priority"] = prio_map[k]
                    updated_pats += 1
            if updated_pats > 0:
                pat_str = json.dumps(pat_data, indent=2)
                run_cmd(["ssh", "lynx", f"cat << 'EOF' > /var/lib/noobia/autonomy/patterns.json\n{pat_str}\nEOF"], timeout=6.0)
        except Exception:
            pass

    return {"ok": True, "noob": noob_id, "count": len(cleaned), "restarted": restarted, "events": cleaned}


_STREAM_CACHE: dict[str, Any] = {
    "key": "",
    "ts": 0.0,
    "data": None
}
_STREAM_LOCK = threading.Lock()


def parse_sensory_stream_line(line: str) -> dict:
    """Parse a single line from Lynx debug_raw.txt or debug_translated.txt."""
    line = line.strip()
    if not line:
        return {}

    # 1. NOOBIA format: "15:28:19 [SENSE] NOOBIA P20 compass status.sample cardinal=North deg=322.9 mag_ut=154.6 | heading North (322.9°), flux 154.6 uT"
    pattern = r"^(?P<time>\d{2}:\d{2}:\d{2})\s*(?:\[(?P<tag>[^\]]+)\]\s*)?NOOBIA\s+P(?P<prio>\d+)\s+(?P<sense>[a-zA-Z0-9_-]+)\s+(?P<event>[a-zA-Z0-9_.-]+)(?:\s+(?P<rest>.*))?$"
    m = re.match(pattern, line)
    if m:
        prio = int(m.group("prio"))
        rest = (m.group("rest") or "").strip()
        details = rest
        desc = ""
        if " | " in rest:
            details, desc = rest.split(" | ", 1)
        return {
            "time": m.group("time"),
            "tag": m.group("tag") or "SENSE",
            "prio": prio,
            "sense": m.group("sense"),
            "event": m.group("event"),
            "key": f"{m.group('sense')}.{m.group('event')}",
            "details": details.strip(),
            "description": desc.strip(),
            "raw": line
        }

    # 2. Translated format: "15:27:08 [SENSE] [compass-status-sample] Lynx checked its compass..."
    trans_pat = r"^(?P<time>\d{2}:\d{2}:\d{2})\s*(?:\[(?P<tag>[^\]]+)\]\s*)?\[(?P<key>[^\]]+)\]\s*(?P<desc>.*)$"
    m_t = re.match(trans_pat, line)
    if m_t:
        key = m_t.group("key")
        sense = key.split(".")[0] if "." in key else key.split("-")[0]
        event = key.split(".", 1)[1] if "." in key else (key.split("-", 1)[1] if "-" in key else "")
        return {
            "time": m_t.group("time"),
            "tag": m_t.group("tag") or "SENSE",
            "prio": None,
            "sense": sense,
            "event": event,
            "key": key,
            "details": "",
            "description": m_t.group("desc").strip(),
            "raw": line
        }

    # 3. Fallback generic line
    m_pre = re.match(r"^(\d{2}:\d{2}:\d{2})\s*(.*)$", line)
    if m_pre:
        time_prefix = m_pre.group(1)
        line_body = m_pre.group(2)
    else:
        time_prefix = ""
        line_body = line

    return {
        "time": time_prefix,
        "tag": "",
        "prio": None,
        "sense": "",
        "event": "",
        "key": "",
        "details": "",
        "description": line_body,
        "raw": line
    }


def get_sensory_stream_for_noob(noob_id: str, tail: int = 40, mode: str = "raw") -> dict:
    """Read and parse real-time sensory lines for a given Noob."""
    noob_id = noob_id.lower()
    try:
        tail = max(5, min(200, int(tail)))
    except (ValueError, TypeError):
        tail = 40
    mode = "translated" if mode == "translated" else "raw"

    cache_key = f"{noob_id}:{mode}:{tail}"
    now = time.time()

    with _STREAM_LOCK:
        if cache_key == _STREAM_CACHE["key"] and (now - _STREAM_CACHE["ts"]) < 1.0:
            return _STREAM_CACHE["data"]

    parsed_lines = []
    source_file = ""

    if noob_id == "lynx":
        filename = "debug_translated.txt" if mode == "translated" else "debug_raw.txt"
        source_file = f"/run/lynx/{filename}"
        code, out, _ = run_cmd(["ssh", "-o", "ConnectTimeout=2", "lynx", f"tail -n {tail} {source_file} 2>/dev/null"], timeout=3.5)
        if code == 0 and out.strip():
            raw_lines = [l for l in out.strip().splitlines() if l.strip()]
            for line in raw_lines:
                p = parse_sensory_stream_line(line)
                if p:
                    parsed_lines.append(p)

    res = {
        "ok": True,
        "noob": noob_id,
        "mode": mode,
        "source": source_file,
        "count": len(parsed_lines),
        "lines": parsed_lines,
        "timestamp": now,
    }

    with _STREAM_LOCK:
        _STREAM_CACHE["key"] = cache_key
        _STREAM_CACHE["ts"] = now
        _STREAM_CACHE["data"] = res

    return res


# ----------------------------------------------------------------------
# Web Server & REST API
# ----------------------------------------------------------------------

class SensesGUIHandler(BaseHTTPRequestHandler):
    def _send_json(self, data: Any, code: int = 200):
        body = json.dumps(data, indent=2).encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "application/json; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()
        self.wfile.write(body)

    def _send_html(self, html_text: str, code: int = 200):
        body = html_text.encode("utf-8")
        self.send_response(code)
        self.send_header("Content-Type", "text/html; charset=utf-8")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_OPTIONS(self):
        self.send_response(200)
        self.send_header("Access-Control-Allow-Origin", "*")
        self.send_header("Access-Control-Allow-Methods", "GET, POST, DELETE, OPTIONS")
        self.send_header("Access-Control-Allow-Headers", "Content-Type")
        self.end_headers()

    def do_GET(self):
        u = urlparse(self.path)
        path = u.path

        if path in ("/", "/index.html"):
            index_file = STATIC_DIR / "index.html"
            if index_file.is_file():
                return self._send_html(index_file.read_text(encoding="utf-8"))
            return self._send_html(DEFAULT_HTML)

        if path == "/api/noobs":
            result = []
            for k, v in NOOB_CONFIGS.items():
                online = check_host_ping(v.get("host", ""))
                result.append({
                    "id": k,
                    "name": v["name"],
                    "title": v["title"],
                    "icon": v["icon"],
                    "host": v["host"],
                    "online": online,
                    "services_count": len(v.get("services", [])),
                    "has_senses_db": v.get("remote_pattern_file") is not None or v.get("local_pattern_file") is not None
                })
            return self._send_json({"noobs": result})

        # /api/noob/<name>/senses_db
        m_senses = re.match(r"^/api/noob/([a-zA-Z0-9_-]+)/senses_db$", path)
        if m_senses:
            noob_id = m_senses.group(1)
            if noob_id not in NOOB_CONFIGS:
                return self._send_json({"error": f"Unknown Noob: {noob_id}"}, 404)

            if noob_id == "lynx":
                data = get_lynx_patterns()
                # Also fetch trigger config & hearing switch
                code, hearing_out, _ = run_cmd(["ssh", "-o", "ConnectTimeout=2", "lynx", "cat /var/lib/noobia/senses/hearing/enabled 2>/dev/null"])
                hearing_val = hearing_out.strip() if code == 0 else "0"
                return self._send_json({
                    "noob_id": noob_id,
                    "patterns": data.get("store", []),
                    "active": data.get("active", []),
                    "capacity": data.get("capacity", 200),
                    "hearing_enabled": hearing_val == "1",
                    "trigger_config": {
                        "window_s": 20,
                        "max_lines": 15,
                        "priority_mode": "sum",
                        "priority_threshold": 20,
                        "uniform_priority": 20
                    }
                })
            else:
                return self._send_json({
                    "noob_id": noob_id,
                    "patterns": [],
                    "active": [],
                    "capacity": 100,
                    "message": f"Senses DB for {noob_id} is synchronized via Council mesh or local hardware hooks."
                })

        # /api/noob/<name>/services
        m_services = re.match(r"^/api/noob/([a-zA-Z0-9_-]+)/services$", path)
        if m_services:
            noob_id = m_services.group(1)
            if noob_id not in NOOB_CONFIGS:
                return self._send_json({"error": f"Unknown Noob: {noob_id}"}, 404)
            return self._send_json({
                "noob_id": noob_id,
                "services": get_services_status(noob_id)
            })

        # /api/noob/<name>/tools
        m_tools = re.match(r"^/api/noob/([a-zA-Z0-9_-]+)/tools$", path)
        if m_tools:
            noob_id = m_tools.group(1)
            if noob_id not in NOOB_CONFIGS:
                return self._send_json({"error": f"Unknown Noob: {noob_id}"}, 404)
            return self._send_json({
                "noob_id": noob_id,
                "tools": scan_tools(noob_id)
            })

        # /api/noob/<name>/autonomy_config
        m_auto = re.match(r"^/api/noob/([a-zA-Z0-9_-]+)/autonomy_config$", path)
        if m_auto:
            noob_id = m_auto.group(1).lower()
            if noob_id not in NOOB_CONFIGS and noob_id not in ("bee", "iris", "rose", "lynx", "nexus", "lolth"):
                return self._send_json({"error": f"Unknown Noob: {noob_id}"}, 404)
            return self._send_json(get_autonomy_config_for_noob(noob_id))

        # /api/noob/<name>/event_priorities
        m_prios = re.match(r"^/api/noob/([a-zA-Z0-9_-]+)/event_priorities$", path)
        if m_prios:
            noob_id = m_prios.group(1).lower()
            return self._send_json(get_event_priorities_for_noob(noob_id))

        # /api/noob/<name>/sensory_stream
        m_stream = re.match(r"^/api/noob/([a-zA-Z0-9_-]+)/sensory_stream$", path)
        if m_stream:
            noob_id = m_stream.group(1).lower()
            qs = parse_qs(u.query)
            try:
                tail = int(qs.get("tail", ["40"])[0])
            except (ValueError, TypeError):
                tail = 40
            mode = qs.get("mode", ["raw"])[0] if qs.get("mode") else "raw"
            return self._send_json(get_sensory_stream_for_noob(noob_id, tail=tail, mode=mode))

        self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def do_POST(self):
        u = urlparse(self.path)
        path = u.path

        try:
            length = int(self.headers.get("Content-Length", 0))
            raw_body = self.rfile.read(length).decode("utf-8") if length > 0 else "{}"
            payload = json.loads(raw_body)
        except Exception as exc:
            return self._send_json({"error": f"Invalid JSON body: {exc}"}, 400)

        # /api/noob/<name>/senses_db/pattern
        m_pat = re.match(r"^/api/noob/([a-zA-Z0-9_-]+)/senses_db/pattern$", path)
        if m_pat:
            noob_id = m_pat.group(1)
            if noob_id != "lynx":
                return self._send_json({"error": f"Senses DB editing currently supported for Lynx"}, 400)

            pat = payload.get("pattern")
            if not isinstance(pat, dict) or not pat.get("id"):
                return self._send_json({"error": "Pattern must have an 'id'"}, 400)

            # Ensure required fields
            pat.setdefault("hits", 0)
            pat.setdefault("origin", "gui_editor")
            pat.setdefault("to_noob", True)
            pat.setdefault("cooldown_s", 0.0)
            if "match" not in pat or not isinstance(pat["match"], dict):
                return self._send_json({"error": "Pattern 'match' must be a dictionary"}, 400)

            # Load current
            data = get_lynx_patterns()
            store = data.get("store", [])
            # Update or append
            idx = next((i for i, p in enumerate(store) if p.get("id") == pat["id"]), None)
            if idx is not None:
                store[idx] = pat
            else:
                store.append(pat)
            data["store"] = store

            ok, msg = save_lynx_patterns(data)
            return self._send_json({"ok": ok, "message": msg, "pattern": pat}, 200 if ok else 500)

        # /api/noob/<name>/senses_db/test
        m_test = re.match(r"^/api/noob/([a-zA-Z0-9_-]+)/senses_db/test$", path)
        if m_test:
            noob_id = m_test.group(1)
            pattern = payload.get("pattern")
            line = payload.get("line", "")
            if not isinstance(pattern, dict) or not line:
                return self._send_json({"error": "Must provide 'pattern' dict and 'line' string"}, 400)

            res = test_pattern_match(pattern, line)
            return self._send_json(res)

        # /api/noob/<name>/services/<service_id>/restart
        m_restart = re.match(r"^/api/noob/([a-zA-Z0-9_-]+)/services/([a-zA-Z0-9_-]+)/restart$", path)
        if m_restart:
            noob_id = m_restart.group(1)
            sid = m_restart.group(2)
            if noob_id == "lynx":
                code, out, err = run_cmd(["ssh", "lynx", f"rc-service {sid} restart"])
                return self._send_json({"ok": code == 0, "stdout": out, "stderr": err})
            elif noob_id == "nexus":
                code, out, err = run_cmd(["sudo", "-n", "systemctl", "restart", f"{sid}.service"])
                return self._send_json({"ok": code == 0, "stdout": out, "stderr": err})
            return self._send_json({"error": "Remote restart unsupported for this Noob"}, 400)

        # /api/noob/lynx/toggle_hearing
        if path == "/api/noob/lynx/toggle_hearing":
            return self._send_json({"error": "Hearing is strictly controlled by the touchscreen button on Lynx only."}, 403)

        # /api/noob/<name>/autonomy_config
        m_auto = re.match(r"^/api/noob/([a-zA-Z0-9_-]+)/autonomy_config$", path)
        if m_auto:
            noob_id = m_auto.group(1).lower()
            if noob_id not in NOOB_CONFIGS and noob_id not in ("bee", "iris", "rose", "lynx", "nexus", "lolth"):
                return self._send_json({"error": f"Unknown Noob: {noob_id}"}, 404)
            restart_service = bool(payload.get("restart_service", False))
            res = save_autonomy_config_for_noob(noob_id, payload, restart_service=restart_service)
            return self._send_json(res, 200 if res.get("ok") else 400)

        # /api/noob/<name>/event_priorities
        m_prios = re.match(r"^/api/noob/([a-zA-Z0-9_-]+)/event_priorities$", path)
        if m_prios:
            noob_id = m_prios.group(1).lower()
            events = payload.get("events", [])
            restart_service = bool(payload.get("restart_service", False))
            res = save_event_priorities_for_noob(noob_id, events, restart_service=restart_service)
            return self._send_json(res, 200 if res.get("ok") else 400)

        self.send_error(HTTPStatus.NOT_FOUND, "Not found")

    def do_DELETE(self):
        u = urlparse(self.path)
        path = u.path

        # /api/noob/<name>/senses_db/pattern/<pattern_id>
        m_del = re.match(r"^/api/noob/([a-zA-Z0-9_-]+)/senses_db/pattern/([a-zA-Z0-9_.-]+)$", path)
        if m_del:
            noob_id = m_del.group(1)
            pat_id = m_del.group(2)
            if noob_id != "lynx":
                return self._send_json({"error": "Delete only supported for Lynx currently"}, 400)

            data = get_lynx_patterns()
            store = data.get("store", [])
            initial_len = len(store)
            data["store"] = [p for p in store if p.get("id") != pat_id]
            if len(data["store"]) == initial_len:
                return self._send_json({"error": f"Pattern {pat_id} not found"}, 404)

            ok, msg = save_lynx_patterns(data)
            return self._send_json({"ok": ok, "message": f"Deleted {pat_id}: {msg}"}, 200 if ok else 500)

        self.send_error(HTTPStatus.NOT_FOUND, "Not found")


# Embedded modern responsive UI
DEFAULT_HTML = r"""<!doctype html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Noobia Senses & Tools Manager</title>
<style>
:root {
  --bg: #090d16;
  --panel: #111827;
  --panel-border: #1f293d;
  --accent: #00ffd5;
  --accent-glow: rgba(0, 255, 213, 0.2);
  --blue: #38bdf8;
  --green: #10b981;
  --amber: #f59e0b;
  --red: #ef4444;
  --text: #f3f4f6;
  --text-muted: #9ca3af;
  --font-mono: ui-monospace, SFMono-Regular, Menlo, Monaco, Consolas, monospace;
}
* { box-sizing: border-box; margin: 0; padding: 0; }
body {
  font-family: -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, sans-serif;
  background: var(--bg);
  color: var(--text);
  line-height: 1.5;
  padding: 1.5rem;
  max-width: 1400px;
  margin: 0 auto;
}
header {
  display: flex;
  justify-content: space-between;
  align-items: center;
  border-bottom: 1px solid var(--panel-border);
  padding-bottom: 1rem;
  margin-bottom: 1.5rem;
}
.brand { display: flex; align-items: center; gap: 0.8rem; }
.brand h1 { font-size: 1.35rem; font-weight: 700; color: #fff; letter-spacing: -0.02em; }
.brand span { color: var(--accent); font-size: 0.85rem; font-family: var(--font-mono); text-transform: uppercase; }

/* Noob Selector Pills */
.noob-selector {
  display: flex;
  gap: 0.5rem;
  background: #0d131f;
  padding: 0.3rem;
  border-radius: 0.6rem;
  border: 1px solid var(--panel-border);
}
.noob-btn {
  background: transparent;
  border: none;
  color: var(--text-muted);
  padding: 0.45rem 0.9rem;
  border-radius: 0.4rem;
  font-size: 0.9rem;
  font-weight: 600;
  cursor: pointer;
  display: flex;
  align-items: center;
  gap: 0.4rem;
  transition: all 0.15s ease;
}
.noob-btn:hover { color: #fff; background: rgba(255,255,255,0.05); }
.noob-btn.active { background: var(--accent); color: #000; box-shadow: 0 0 12px var(--accent-glow); }

/* Main Tabs */
.tabs {
  display: flex;
  gap: 1rem;
  border-bottom: 1px solid var(--panel-border);
  margin-bottom: 1.5rem;
}
.tab-btn {
  background: none;
  border: none;
  color: var(--text-muted);
  font-size: 0.95rem;
  font-weight: 600;
  padding: 0.6rem 0.2rem;
  cursor: pointer;
  position: relative;
  display: flex;
  align-items: center;
  gap: 0.5rem;
}
.tab-btn:hover { color: #fff; }
.tab-btn.active { color: var(--accent); }
.tab-btn.active::after {
  content: '';
  position: absolute;
  bottom: -1px; left: 0; right: 0;
  height: 2px;
  background: var(--accent);
}
.badge-count {
  background: rgba(255,255,255,0.1);
  color: #fff;
  padding: 0.1rem 0.5rem;
  border-radius: 1rem;
  font-size: 0.75rem;
  font-family: var(--font-mono);
}

@keyframes pulse-dot {
  0% { transform: scale(0.95); opacity: 0.8; }
  50% { transform: scale(1.25); opacity: 1; box-shadow: 0 0 8px #10b981; }
  100% { transform: scale(0.95); opacity: 0.8; }
}
.live-dot {
  width: 8px;
  height: 8px;
  border-radius: 50%;
  background: #10b981;
  display: inline-block;
  animation: pulse-dot 1.8s infinite ease-in-out;
}
.stream-line {
  display: flex;
  align-items: baseline;
  gap: 0.6rem;
  padding: 0.3rem 0.5rem;
  border-bottom: 1px solid rgba(255,255,255,0.03);
  border-radius: 0.25rem;
  font-family: var(--font-mono);
  font-size: 0.82rem;
  transition: background 0.1s;
}
.stream-line:hover {
  background: rgba(255,255,255,0.05);
}

/* Overview Bar */
.overview-bar {
  display: grid;
  grid-template-columns: repeat(auto-fit, minmax(220px, 1fr));
  gap: 1rem;
  margin-bottom: 1.5rem;
}
.stat-card {
  background: var(--panel);
  border: 1px solid var(--panel-border);
  border-radius: 0.6rem;
  padding: 1rem;
}
.stat-card .lbl { font-size: 0.78rem; text-transform: uppercase; color: var(--text-muted); letter-spacing: 0.05em; font-weight: 600; }
.stat-card .val { font-size: 1.5rem; font-weight: 700; margin-top: 0.2rem; color: #fff; display: flex; align-items: center; gap: 0.5rem; }

/* Filter & Action Toolbar */
.toolbar {
  display: flex;
  justify-content: space-between;
  align-items: center;
  gap: 1rem;
  margin-bottom: 1rem;
  flex-wrap: wrap;
}
.search-input {
  background: var(--panel);
  border: 1px solid var(--panel-border);
  color: #fff;
  padding: 0.55rem 0.9rem;
  border-radius: 0.5rem;
  font-size: 0.9rem;
  width: 280px;
}
.search-input:focus { outline: none; border-color: var(--accent); }
.filter-select {
  background: var(--panel);
  border: 1px solid var(--panel-border);
  color: #fff;
  padding: 0.55rem 0.9rem;
  border-radius: 0.5rem;
  font-size: 0.9rem;
}
.btn-primary {
  background: var(--accent);
  color: #000;
  border: none;
  font-weight: 700;
  padding: 0.55rem 1.1rem;
  border-radius: 0.5rem;
  cursor: pointer;
  display: flex;
  align-items: center;
  gap: 0.4rem;
}
.btn-primary:hover { opacity: 0.9; }
.btn-secondary {
  background: #1e293b;
  color: #fff;
  border: 1px solid var(--panel-border);
  padding: 0.55rem 1rem;
  border-radius: 0.5rem;
  cursor: pointer;
  font-weight: 600;
}
.btn-secondary:hover { background: #283548; }

/* Grid of Cards */
.grid-cards {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(360px, 1fr));
  gap: 1rem;
}
.card {
  background: var(--panel);
  border: 1px solid var(--panel-border);
  border-radius: 0.6rem;
  padding: 1.1rem;
  display: flex;
  flex-direction: column;
  gap: 0.6rem;
  position: relative;
}
.card:hover { border-color: rgba(0, 255, 213, 0.4); }
.card-header { display: flex; justify-content: space-between; align-items: flex-start; }
.card-title { font-size: 1rem; font-weight: 700; color: var(--blue); font-family: var(--font-mono); }
.pill {
  font-size: 0.72rem;
  padding: 0.15rem 0.5rem;
  border-radius: 0.4rem;
  font-weight: 600;
  text-transform: uppercase;
}
.pill.sense { background: rgba(56, 189, 248, 0.15); color: var(--blue); }
.pill.active { background: rgba(16, 185, 129, 0.15); color: var(--green); }
.pill.stopped { background: rgba(239, 68, 68, 0.15); color: var(--red); }
.pill.tool-reflex { background: rgba(245, 158, 11, 0.15); color: var(--amber); }

.prop-row { font-size: 0.85rem; color: var(--text-muted); }
.prop-row strong { color: #e5e7eb; }
.template-box {
  background: #090e17;
  border: 1px solid #1a2333;
  padding: 0.6rem 0.8rem;
  border-radius: 0.4rem;
  font-size: 0.88rem;
  color: #a7f3d0;
  font-family: var(--font-mono);
  word-break: break-word;
}
.card-actions {
  display: flex;
  gap: 0.5rem;
  margin-top: 0.4rem;
  padding-top: 0.6rem;
  border-top: 1px solid #1b2434;
}
.btn-sm {
  background: transparent;
  border: 1px solid var(--panel-border);
  color: var(--text-muted);
  padding: 0.3rem 0.6rem;
  border-radius: 0.3rem;
  font-size: 0.8rem;
  cursor: pointer;
}
.btn-sm:hover { color: #fff; background: rgba(255,255,255,0.05); }
.btn-sm.danger:hover { color: var(--red); border-color: var(--red); }

/* Modal */
.modal-overlay {
  display: none;
  position: fixed;
  inset: 0;
  background: rgba(0,0,0,0.7);
  backdrop-filter: blur(4px);
  z-index: 1000;
  align-items: center;
  justify-content: center;
}
.modal-overlay.open { display: flex; }
.modal {
  background: var(--panel);
  border: 1px solid var(--panel-border);
  border-radius: 0.8rem;
  width: 90%;
  max-width: 680px;
  max-height: 90vh;
  overflow-y: auto;
  padding: 1.5rem;
  box-shadow: 0 10px 25px rgba(0,0,0,0.5);
}
.modal-header { display: flex; justify-content: space-between; align-items: center; margin-bottom: 1.2rem; }
.modal-header h3 { font-size: 1.2rem; font-weight: 700; color: #fff; }
.close-btn { background: none; border: none; color: var(--text-muted); font-size: 1.5rem; cursor: pointer; }
.form-group { margin-bottom: 1rem; }
.form-group label { display: block; font-size: 0.82rem; font-weight: 600; color: var(--text-muted); margin-bottom: 0.3rem; text-transform: uppercase; }
.form-control {
  width: 100%;
  background: #090e17;
  border: 1px solid var(--panel-border);
  color: #fff;
  padding: 0.6rem 0.8rem;
  border-radius: 0.4rem;
  font-size: 0.9rem;
  font-family: inherit;
}
.form-control:focus { outline: none; border-color: var(--accent); }
textarea.form-control { resize: vertical; min-height: 70px; font-family: var(--font-mono); }
.form-actions { display: flex; justify-content: flex-end; gap: 0.8rem; margin-top: 1.5rem; }

/* Test Output Box */
.test-res {
  background: #090e17;
  border: 1px solid var(--panel-border);
  border-radius: 0.4rem;
  padding: 0.8rem;
  margin-top: 0.8rem;
  font-family: var(--font-mono);
  font-size: 0.85rem;
}
.test-res.ok { border-color: var(--green); color: #6ee7b7; }
.test-res.fail { border-color: var(--red); color: #fca5a5; }
</style>
</head>
<body>

<header>
  <div class="brand">
    <div style="font-size: 1.8rem">🩺</div>
    <div>
      <h1>Noobia Senses &amp; Tools Manager</h1>
      <span>Aigel Diagnostics &amp; Autonomy Engine</span>
    </div>
  </div>
  <div class="noob-selector" id="noob-pills"></div>
</header>

<div class="overview-bar" id="overview-bar"></div>

<div class="tabs">
  <button class="tab-btn active" data-tab="senses-db">🎯 Senses DB <span class="badge-count" id="count-patterns">0</span></button>
  <button class="tab-btn" data-tab="services">⚙️ Sensory Services <span class="badge-count" id="count-services">0</span></button>
  <button class="tab-btn" data-tab="tools">🛠️ Available Tools <span class="badge-count" id="count-tools">0</span></button>
  <button class="tab-btn" data-tab="autonomy">⚡ Autonomy Loop</button>
  <button class="tab-btn" data-tab="priorities">📋 Event Priorities <span class="badge-count" id="count-priorities">0</span></button>
</div>

<!-- TAB 1: Senses DB -->
<div id="tab-senses-db" class="tab-content">
  <div class="toolbar">
    <div style="display:flex; gap:0.6rem; align-items:center;">
      <input type="text" id="search-patterns" class="search-input" placeholder="Search patterns by ID, sense, template...">
      <select id="filter-sense" class="filter-select">
        <option value="">All Senses</option>
      </select>
    </div>
    <div style="display:flex; gap:0.6rem;">
      <button class="btn-secondary" onclick="openTestModal()">🧪 Pattern Tester</button>
      <button class="btn-primary" onclick="openPatternModal()">➕ Add Pattern</button>
    </div>
  </div>
  <div class="grid-cards" id="patterns-grid"></div>
</div>

<!-- TAB 2: Sensory Services -->
<div id="tab-services" class="tab-content" style="display:none;">
  <div class="toolbar">
    <div class="prop-row">Live background processes capturing and routing senses.</div>
    <button class="btn-secondary" onclick="loadServices()">🔄 Refresh Status</button>
  </div>
  <div class="grid-cards" id="services-grid"></div>
</div>

<!-- TAB 3: Tools -->
<div id="tab-tools" class="tab-content" style="display:none;">
  <div class="toolbar">
    <input type="text" id="search-tools" class="search-input" placeholder="Search tools or aliases...">
    <div class="prop-row">★ = Allowed in autonomous SENSE reflex mode</div>
  </div>
  <div class="grid-cards" id="tools-grid"></div>
</div>

<!-- TAB 4: Autonomy Loop -->
<div id="tab-autonomy" class="tab-content" style="display:none;">
  <div class="toolbar" style="flex-wrap:wrap; gap:1rem; align-items:center;">
    <div>
      <div style="font-weight:700; font-size:1.05rem; color:#fff;" id="auto-title">⚡ Autonomy Loop Configuration</div>
      <div class="prop-row" id="auto-subtitle">Chunking window, volume bounds, and priority triggers for Lynx.</div>
    </div>
    <div style="display:flex; gap:0.5rem; align-items:center;">
      <span style="font-size:0.8rem; color:var(--text-muted); text-transform:uppercase; font-weight:600;">Presets:</span>
      <button class="btn-sm" onclick="applyAutonomyPreset('fast')">⚡ Fast (20s/P20)</button>
      <button class="btn-sm" onclick="applyAutonomyPreset('relaxed')">🧘 Relaxed (60s/P40)</button>
      <button class="btn-sm" onclick="applyAutonomyPreset('batch')">📦 Batch (120s/30L)</button>
    </div>
  </div>

  <form id="autonomy-form" onsubmit="saveAutonomyConfig(event)">
    <div style="display:grid; grid-template-columns: repeat(auto-fit, minmax(320px, 1fr)); gap:1.2rem; margin-top:1rem;">
      
      <!-- Card 1: Timed Trigger -->
      <div class="card" style="border-top: 3px solid var(--accent);">
        <div class="card-header">
          <div class="card-title">⏱️ Timed Trigger</div>
          <span class="card-badge">Timeout</span>
        </div>
        <p style="font-size:0.8rem; color:var(--text-muted); margin-bottom:1rem;">
          Chunks close on elapsed time if at least one event is present. Strips un-triggered priority lines to carry forward.
        </p>
        <div class="form-group">
          <label>Window Duration (seconds)</label>
          <input type="number" step="1" min="1" max="3600" id="auto-window-s" class="form-control" required>
          <span style="font-size:0.75rem; color:var(--text-muted);">Closes chunk when time elapses and lines exist.</span>
        </div>
        <div class="form-group">
          <label>Inactivity Silence Timeout (seconds)</label>
          <input type="number" step="1" min="10" max="86400" id="auto-silence-s" class="form-control" required>
          <span style="font-size:0.75rem; color:var(--text-muted);">Emits view.silent to Aigel when no events arrive.</span>
        </div>
        <div class="form-group">
          <label>Autonomy Heartbeat (seconds)</label>
          <input type="number" step="1" min="10" max="3600" id="auto-heartbeat-s" class="form-control" required>
          <span style="font-size:0.75rem; color:var(--text-muted);">Periodic liveness beacon in sensory log.</span>
        </div>
        <div class="form-group">
          <label>Loop Poll Interval (seconds)</label>
          <input type="number" step="0.1" min="0.1" max="60" id="auto-interval-s" class="form-control" required>
          <span style="font-size:0.75rem; color:var(--text-muted);">Cadence of autonomyd sensory event reader.</span>
        </div>
      </div>

      <!-- Card 2: Number of Lines Trigger (Volume) -->
      <div class="card" style="border-top: 3px solid #3b82f6;">
        <div class="card-header">
          <div class="card-title">📊 Lines &amp; Volume Trigger</div>
          <span class="card-badge">Volume</span>
        </div>
        <p style="font-size:0.8rem; color:var(--text-muted); margin-bottom:1rem;">
          Prevents sensory flooding by immediately closing and delivering chunks when burst thresholds are crossed.
        </p>
        <div class="form-group">
          <label>Max Lines Per Chunk</label>
          <input type="number" step="1" min="1" max="500" id="auto-max-lines" class="form-control" required>
          <span style="font-size:0.75rem; color:var(--text-muted);">Non-self-caused events before volume close.</span>
        </div>
        <div class="form-group">
          <label>Hard Chunk Lines Ceiling</label>
          <input type="number" step="1" min="10" max="1000" id="auto-max-chunk-lines" class="form-control" required>
          <span style="font-size:0.75rem; color:var(--text-muted);">Absolute max lines including carried priority items.</span>
        </div>
        <div class="form-group">
          <label>Max Bytes Per Chunk</label>
          <input type="number" step="512" min="1024" max="262144" id="auto-max-bytes" class="form-control" required>
          <span style="font-size:0.75rem; color:var(--text-muted);">Payload byte cap before immediate volume delivery.</span>
        </div>
        <div class="form-group" style="margin-top:1.2rem;">
          <label style="display:flex; align-items:center; gap:0.5rem; text-transform:none; cursor:pointer;">
            <input type="checkbox" id="auto-volume-resets-priority">
            <span><strong>Volume Resets Priority</strong> (flush carried priority items on volume delivery)</span>
          </label>
        </div>
      </div>

      <!-- Card 3: Priority Trigger -->
      <div class="card" style="border-top: 3px solid #ef4444;">
        <div class="card-header">
          <div class="card-title">🚨 Priority Trigger</div>
          <span class="card-badge" style="background:rgba(239,68,68,0.2); color:#fca5a5;">Urgency</span>
        </div>
        <p style="font-size:0.8rem; color:var(--text-muted); margin-bottom:1rem;">
          Immediate cognitive delivery when urgent events (touch, speech, alarms) require immediate agent response.
        </p>
        <div class="form-group">
          <label>Priority Evaluation Mode</label>
          <select id="auto-priority-mode" class="form-control">
            <option value="sum">Sum Mode (Cumulative Priority Sum &ge; Threshold)</option>
            <option value="legacy">Legacy Mode (Count &ge; Pn Value)</option>
          </select>
          <span style="font-size:0.75rem; color:var(--text-muted);">Sum mode is recommended for reactive touch &amp; hearing.</span>
        </div>
        <div class="form-group">
          <label>Priority Threshold</label>
          <input type="number" step="1" min="1" max="1000" id="auto-priority-threshold" class="form-control" required>
          <span style="font-size:0.75rem; color:var(--text-muted);">Cumulative sum or event count required to trigger.</span>
        </div>
        <div class="form-group">
          <label>Uniform Priority Override</label>
          <input type="number" step="1" min="0" max="100" id="auto-uniform-priority" class="form-control" required>
          <span style="font-size:0.75rem; color:var(--text-muted);">0 = respect event's native Pn; 20 = normalize all Pn to 20.</span>
        </div>
        <div class="form-group" style="margin-top:1.2rem;">
          <label style="display:flex; align-items:center; gap:0.5rem; text-transform:none; cursor:pointer;">
            <input type="checkbox" id="auto-carry-priority">
            <span><strong>Carry Priority Lines</strong> across timeouts (instead of sending immediately)</span>
          </label>
        </div>
      </div>

      <!-- Card 4: Harness & Aigel Integration -->
      <div class="card" style="border-top: 3px solid #a855f7;">
        <div class="card-header">
          <div class="card-title">🧠 Harness &amp; Aigel Integration</div>
          <span class="card-badge" style="background:rgba(168,85,247,0.2); color:#d8b4fe;">Harness</span>
        </div>
        <p style="font-size:0.8rem; color:var(--text-muted); margin-bottom:1rem;">
          Controls background queueing, chunk expansion when busy, and bedside nurse Aigel ingestion.
        </p>
        <div class="form-group">
          <label>Max Chunks Per Hour</label>
          <input type="number" step="1" min="1" max="600" id="auto-max-per-hour" class="form-control" required>
          <span style="font-size:0.75rem; color:var(--text-muted);">Rate limiter guard preventing inference flooding.</span>
        </div>
        <div class="form-group" style="margin-top:1.2rem;">
          <label style="display:flex; align-items:center; gap:0.5rem; text-transform:none; cursor:pointer;">
            <input type="checkbox" id="auto-combine">
            <span><strong>Combine Chunks When Busy</strong> (expand collection window while agent is responding)</span>
          </label>
        </div>
        <div class="form-group" style="margin-top:0.8rem;">
          <label style="display:flex; align-items:center; gap:0.5rem; text-transform:none; cursor:pointer;">
            <input type="checkbox" id="auto-async-aigel">
            <span><strong>Async Aigel Dispatch</strong> (dispatch without blocking harness loop)</span>
          </label>
        </div>
        <div class="form-group" style="margin-top:0.8rem;">
          <label style="display:flex; align-items:center; gap:0.5rem; text-transform:none; cursor:pointer;">
            <input type="checkbox" id="auto-aigel-enabled">
            <span><strong>Aigel Ingestion Enabled</strong> (forward unexplained sensory chunks to bedside nurse)</span>
          </label>
        </div>
      </div>

    </div>

    <!-- Actions & Status Bar -->
    <div style="margin-top:1.5rem; padding:1.2rem; background:var(--panel); border:1px solid var(--panel-border); border-radius:0.6rem; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:1rem;">
      <label style="display:flex; align-items:center; gap:0.5rem; cursor:pointer; font-size:0.9rem;">
        <input type="checkbox" id="auto-restart-daemon" checked>
        <span>🔄 <strong>Restart autonomy daemon on save</strong> (safe OpenRC restart on Lynx)</span>
      </label>
      <div style="display:flex; gap:0.8rem; align-items:center;">
        <span id="auto-status-msg" style="font-size:0.85rem; font-weight:600;"></span>
        <button type="submit" class="btn-primary" id="btn-save-autonomy" style="font-size:0.95rem; padding:0.6rem 1.4rem;">💾 Save &amp; Apply Autonomy Config</button>
      </div>
    </div>
  </form>
</div>

<!-- TAB 5: Event Priorities Table -->
<div id="tab-priorities" class="tab-content" style="display:none;">
  <div class="toolbar" style="flex-wrap:wrap; gap:1rem; align-items:center;">
    <div>
      <div style="font-weight:700; font-size:1.05rem; color:#fff;" id="prio-title">📋 Sensory Event Priorities Table</div>
      <div class="prop-row" id="prio-subtitle">Directly edit the Pn priority (0..99) emitted for each sensory log event.</div>
    </div>
    <div style="display:flex; gap:0.5rem; align-items:center; flex-wrap:wrap;">
      <span style="font-size:0.8rem; color:var(--text-muted); text-transform:uppercase; font-weight:600;">Presets:</span>
      <button class="btn-sm" onclick="applyPriorityPreset('interactive')">⚡ High Interactive</button>
      <button class="btn-sm" onclick="applyPriorityPreset('balanced')">⚖️ Balanced</button>
      <button class="btn-sm" onclick="applyPriorityPreset('quiet')">🧘 Quiet Monitor</button>
      <button class="btn-sm" onclick="applyPriorityPreset('default')">🔄 Default</button>
      <button class="btn-primary btn-sm" onclick="openAddEventModal()">➕ Add Event Row</button>
    </div>
  </div>

  <div style="display:flex; gap:0.6rem; align-items:center; margin: 1rem 0; flex-wrap:wrap;">
    <input type="text" id="search-priorities" class="search-input" placeholder="Search events by sense, name, or description..." oninput="renderPrioritiesTable()">
    <select id="filter-prio-sense" class="filter-select" onchange="renderPrioritiesTable()">
      <option value="">All Senses</option>
    </select>
    <select id="filter-prio-source" class="filter-select" onchange="renderPrioritiesTable()">
      <option value="">All Sources (DB + Code)</option>
      <option value="db">🎯 Senses DB</option>
      <option value="code">⚙️ Codebase Sensors</option>
      <option value="live">📡 Live Stream</option>
    </select>
    <span id="prio-breakdown-badge" style="font-size:0.8rem; color:var(--text-muted); margin-left:auto; font-weight:600;"></span>
  </div>

  <div style="overflow-x:auto; background:var(--panel); border:1px solid var(--panel-border); border-radius:0.6rem; margin-top:0.5rem;">
    <table style="width:100%; border-collapse:collapse; text-align:left; font-size:0.9rem;">
      <thead>
        <tr style="border-bottom:1px solid var(--panel-border); background:rgba(255,255,255,0.03);">
          <th style="padding:0.75rem 1rem; width:120px;">Sense</th>
          <th style="padding:0.75rem 1rem; width:180px;">Event Name</th>
          <th style="padding:0.75rem 1rem;">Description / Meaning</th>
          <th style="padding:0.75rem 1rem; width:130px;">Priority Pn</th>
          <th style="padding:0.75rem 1rem; width:120px;">Urgency</th>
          <th style="padding:0.75rem 1rem; width:80px; text-align:center;">Action</th>
        </tr>
      </thead>
      <tbody id="priorities-table-body">
        <!-- Rendered rows -->
      </tbody>
    </table>
  </div>

  <!-- Live Sensory Output Stream Panel -->
  <div style="margin-top:1.5rem; background:var(--panel); border:1px solid var(--panel-border); border-radius:0.6rem; padding:1.2rem;">
    <div style="display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:1rem; margin-bottom:1rem;">
      <div style="display:flex; align-items:center; gap:0.8rem;">
        <span style="font-weight:700; font-size:1.05rem; color:#fff;">📡 Live Sensory Output Stream</span>
        <span id="stream-live-indicator" class="badge" style="background:rgba(16,185,129,0.15); border:1px solid #10b981; color:#10b981; font-weight:700; display:inline-flex; align-items:center; gap:0.4rem; padding:0.2rem 0.6rem;">
          <span class="live-dot" id="stream-live-dot"></span>
          <span id="stream-live-text">LIVE</span>
        </span>
        <span id="stream-count-badge" class="badge-count">0 lines</span>
      </div>

      <div style="display:flex; align-items:center; gap:0.6rem; flex-wrap:wrap;">
        <!-- Mode selector: Raw vs English -->
        <div style="display:flex; background:rgba(0,0,0,0.3); border:1px solid var(--panel-border); border-radius:0.4rem; padding:2px;">
          <button id="stream-mode-raw" class="btn-sm" style="background:var(--accent); color:#000; font-weight:600; border:none; border-radius:0.3rem;" onclick="setStreamMode('raw')">Raw Senses (NOOBIA Pn)</button>
          <button id="stream-mode-trans" class="btn-sm" style="background:transparent; color:var(--text-muted); font-weight:600; border:none; border-radius:0.3rem;" onclick="setStreamMode('translated')">Interpreted English</button>
        </div>

        <!-- Auto-scroll toggle -->
        <label style="display:flex; align-items:center; gap:0.4rem; cursor:pointer; font-size:0.85rem; color:var(--text-muted); margin-left:0.4rem;">
          <input type="checkbox" id="stream-autoscroll" checked>
          <span>Auto-scroll</span>
        </label>

        <!-- Pause / Resume button -->
        <button id="btn-stream-toggle" class="btn-sm" onclick="toggleStreamPause()">⏸ Pause</button>

        <!-- Clear button -->
        <button class="btn-sm" onclick="clearStreamLog()">🗑 Clear</button>
      </div>
    </div>

    <!-- Quick filter bar for the stream -->
    <div style="display:flex; gap:0.6rem; align-items:center; margin-bottom:0.8rem; flex-wrap:wrap;">
      <input type="text" id="stream-filter-text" class="search-input" style="flex:1; min-width:200px; font-size:0.85rem; padding:0.4rem 0.7rem;" placeholder="Filter stream (e.g. compass, P20, motion, dark)..." oninput="renderSensoryStream()">
      <select id="stream-filter-prio" class="filter-select" style="font-size:0.85rem; padding:0.4rem 0.7rem;" onchange="renderSensoryStream()">
        <option value="">All Priorities</option>
        <option value="critical">Critical (P &gt;= 40)</option>
        <option value="urgent">Urgent (P 20..39)</option>
        <option value="standard">Standard (P 5..19)</option>
        <option value="info">Info / Background (P 0..4)</option>
      </select>
      <span id="stream-last-updated" style="font-size:0.8rem; color:var(--text-muted); margin-left:auto;">Last poll: never</span>
    </div>

    <!-- Terminal Output Container -->
    <div id="stream-console" style="background:#090d16; border:1px solid #1a2333; border-radius:0.5rem; height:360px; overflow-y:auto; padding:0.8rem; font-family:var(--font-mono); font-size:0.82rem; line-height:1.5;">
      <div id="stream-lines-container">
        <!-- Rendered lines -->
      </div>
    </div>
  </div>

  <!-- Actions Bar -->
  <div style="margin-top:1.5rem; padding:1.2rem; background:var(--panel); border:1px solid var(--panel-border); border-radius:0.6rem; display:flex; justify-content:space-between; align-items:center; flex-wrap:wrap; gap:1rem;">
    <label style="display:flex; align-items:center; gap:0.5rem; cursor:pointer; font-size:0.9rem;">
      <input type="checkbox" id="prio-restart-daemon" checked>
      <span>🔄 <strong>Restart sensory services on save</strong> (reloads lynx-senses &amp; autonomyd on Lynx)</span>
    </label>
    <div style="display:flex; gap:0.8rem; align-items:center;">
      <span id="prio-status-msg" style="font-size:0.85rem; font-weight:600;"></span>
      <button class="btn-primary" id="btn-save-priorities" onclick="saveEventPriorities()" style="font-size:0.95rem; padding:0.6rem 1.4rem;">💾 Save &amp; Apply Event Priorities</button>
    </div>
  </div>
</div>

<!-- Pattern Add/Edit Modal -->
<div class="modal-overlay" id="pattern-modal">
  <div class="modal">
    <div class="modal-header">
      <h3 id="modal-pattern-title">Add Pattern</h3>
      <button class="close-btn" onclick="closeModal('pattern-modal')">&times;</button>
    </div>
    <form id="pattern-form" onsubmit="savePattern(event)">
      <div class="form-group">
        <label>Pattern ID (unique, e.g. hearing-speech)</label>
        <input type="text" id="pat-id" class="form-control" required>
      </div>
      <div style="display:grid; grid-template-columns: 1fr 1fr; gap:1rem;">
        <div class="form-group">
          <label>Sense (e.g. hearing, touch, motion)</label>
          <input type="text" id="pat-sense" class="form-control" required>
        </div>
        <div class="form-group">
          <label>Event (e.g. speech, tap, position.change)</label>
          <input type="text" id="pat-event" class="form-control" required>
        </div>
      </div>
      <div class="form-group">
        <label>Template (rendered message with {variables})</label>
        <textarea id="pat-template" class="form-control" required placeholder="You heard someone say: &quot;{said}&quot;"></textarea>
      </div>
      <div class="form-group">
        <label>Fallback Message</label>
        <input type="text" id="pat-message" class="form-control" placeholder="You heard someone speak.">
      </div>
      <div class="form-group">
        <label>Regex (optional named groups to extract)</label>
        <input type="text" id="pat-regex" class="form-control" placeholder="\| (?P<said>.+)$">
      </div>
      <div style="display:grid; grid-template-columns: 1fr 1fr; gap:1rem;">
        <div class="form-group">
          <label>Cooldown (seconds)</label>
          <input type="number" step="0.5" id="pat-cooldown" class="form-control" value="0.0">
        </div>
        <div class="form-group">
          <label>Deliver to Noob?</label>
          <select id="pat-tonoob" class="form-control">
            <option value="true">Yes (True)</option>
            <option value="false">No (False)</option>
          </select>
        </div>
      </div>
      <div class="form-actions">
        <button type="button" class="btn-secondary" onclick="closeModal('pattern-modal')">Cancel</button>
        <button type="submit" class="btn-primary">Save &amp; Deploy</button>
      </div>
    </form>
  </div>
</div>

<!-- Pattern Tester Modal -->
<div class="modal-overlay" id="tester-modal">
  <div class="modal">
    <div class="modal-header">
      <h3>Live Pattern Tester</h3>
      <button class="close-btn" onclick="closeModal('tester-modal')">&times;</button>
    </div>
    <div class="form-group">
      <label>Select Pattern</label>
      <select id="test-pattern-select" class="form-control"></select>
    </div>
    <div class="form-group">
      <label>Raw Sense Line</label>
      <textarea id="test-line-input" class="form-control" placeholder="NOOBIA P20 hearing speech lang=en | Hello Lynx!"></textarea>
    </div>
    <button class="btn-primary" onclick="runLiveTest()">Test Pattern Match</button>
    <div id="test-result-box" style="display:none;" class="test-res"></div>
  </div>
</div>

<!-- Add Event Priority Modal -->
<div class="modal-overlay" id="add-event-modal">
  <div class="modal">
    <div class="modal-header">
      <h3>Add Sensory Event Priority</h3>
      <button class="close-btn" onclick="closeModal('add-event-modal')">&times;</button>
    </div>
    <form onsubmit="submitAddEventPriority(event)">
      <div style="display:grid; grid-template-columns: 1fr 1fr; gap:1rem;">
        <div class="form-group">
          <label>Sense (e.g. touch, hearing, camera)</label>
          <input type="text" id="add-ev-sense" class="form-control" required placeholder="touch">
        </div>
        <div class="form-group">
          <label>Event Name (e.g. tap, speech, alarm)</label>
          <input type="text" id="add-ev-name" class="form-control" required placeholder="tap">
        </div>
      </div>
      <div class="form-group">
        <label>Description / Trigger Meaning</label>
        <input type="text" id="add-ev-desc" class="form-control" required placeholder="User tapped on touchscreen">
      </div>
      <div class="form-group">
        <label>Priority Pn (0..99)</label>
        <input type="number" id="add-ev-priority" class="form-control" min="0" max="99" value="20" required>
      </div>
      <div class="form-actions">
        <button type="button" class="btn-secondary" onclick="closeModal('add-event-modal')">Cancel</button>
        <button type="submit" class="btn-primary">Add Event to Table</button>
      </div>
    </form>
  </div>
</div>

<script>
let currentNoob = 'lynx';
let allPatterns = [];
let allServices = [];
let allTools = [];

async function init() {
  await loadNoobs();
  setupTabs();
  await selectNoob(currentNoob);
}

async function loadNoobs() {
  try {
    const res = await fetch('/api/noobs');
    const data = await res.json();
    const container = document.getElementById('noob-pills');
    container.innerHTML = data.noobs.map(n => `
      <button class="noob-btn ${n.id === currentNoob ? 'active' : ''}" onclick="selectNoob('${n.id}')">
        <span>${n.icon}</span> <span>${n.name}</span>
      </button>
    `).join('');
  } catch (e) {
    console.error('Failed loading noobs:', e);
  }
}

function setupTabs() {
  document.querySelectorAll('.tab-btn').forEach(btn => {
    btn.addEventListener('click', () => {
      document.querySelectorAll('.tab-btn').forEach(b => b.classList.remove('active'));
      document.querySelectorAll('.tab-content').forEach(c => c.style.display = 'none');
      btn.classList.add('active');
      const targetTab = btn.dataset.tab;
      document.getElementById('tab-' + targetTab).style.display = 'block';

      if (targetTab === 'priorities') {
        startStreamPolling();
      } else {
        stopStreamPolling();
      }
    });
  });
}

async function selectNoob(id) {
  currentNoob = id;
  document.querySelectorAll('.noob-btn').forEach(b => {
    b.classList.toggle('active', b.textContent.includes(id));
  });
  await Promise.all([loadSensesDB(), loadServices(), loadTools(), loadAutonomyConfig(), loadEventPriorities()]);
  updateOverview();
  const activeTabBtn = document.querySelector('.tab-btn.active');
  if (activeTabBtn && activeTabBtn.dataset.tab === 'priorities') {
    pollSensoryStream();
  }
}

async function loadSensesDB() {
  try {
    const res = await fetch(`/api/noob/${currentNoob}/senses_db`);
    const data = await res.json();
    allPatterns = data.patterns || [];
    document.getElementById('count-patterns').textContent = allPatterns.length;

    // Populate sense filter
    const senses = Array.from(new Set(allPatterns.map(p => p.match?.sense).filter(Boolean))).sort();
    const filterSelect = document.getElementById('filter-sense');
    filterSelect.innerHTML = '<option value="">All Senses</option>' + senses.map(s => `<option value="${s}">${s}</option>`).join('');

    renderPatterns();
  } catch (e) {
    console.error('Failed loading patterns:', e);
  }
}

function renderPatterns() {
  const query = document.getElementById('search-patterns').value.toLowerCase();
  const filterSense = document.getElementById('filter-sense').value;

  const filtered = allPatterns.filter(p => {
    const matchSense = !filterSense || p.match?.sense === filterSense;
    const txt = [p.id, p.match?.sense, p.match?.event, p.template, p.message].join(' ').toLowerCase();
    const matchQuery = !query || txt.includes(query);
    return matchSense && matchQuery;
  });

  const grid = document.getElementById('patterns-grid');
  if (!filtered.length) {
    grid.innerHTML = '<div class="prop-row" style="grid-column: 1/-1; text-align: center; padding: 2rem;">No patterns found matching criteria.</div>';
    return;
  }

  grid.innerHTML = filtered.map(p => `
    <div class="card">
      <div class="card-header">
        <div class="card-title">${escapeHtml(p.id)}</div>
        <div style="display:flex; gap:0.4rem;">
          <span class="pill sense">${escapeHtml(p.match?.sense || '')} : ${escapeHtml(p.match?.event || '')}</span>
          ${p.to_noob ? '<span class="pill active">to noob</span>' : ''}
        </div>
      </div>
      <div class="template-box">${escapeHtml(p.template || p.message || '')}</div>
      <div class="prop-row"><strong>Fallback:</strong> ${escapeHtml(p.message || '-')}</div>
      ${p.regex ? `<div class="prop-row" style="font-family:var(--font-mono); font-size:0.78rem;"><strong>Regex:</strong> ${escapeHtml(p.regex)}</div>` : ''}
      <div class="prop-row"><strong>Cooldown:</strong> ${p.cooldown_s || 0}s | <strong>Hits:</strong> ${p.hits || 0} | <strong>Origin:</strong> ${escapeHtml(p.origin || 'system')}</div>
      <div class="card-actions">
        <button class="btn-sm" onclick="editPattern('${escapeHtml(p.id)}')">✏️ Edit</button>
        <button class="btn-sm" onclick="testSpecificPattern('${escapeHtml(p.id)}')">🧪 Test</button>
        <button class="btn-sm danger" onclick="deletePattern('${escapeHtml(p.id)}')">🗑️ Delete</button>
      </div>
    </div>
  `).join('');
}

document.getElementById('search-patterns').addEventListener('input', renderPatterns);
document.getElementById('filter-sense').addEventListener('change', renderPatterns);

async function loadServices() {
  try {
    const res = await fetch(`/api/noob/${currentNoob}/services`);
    const data = await res.json();
    allServices = data.services || [];
    document.getElementById('count-services').textContent = allServices.length;

    const grid = document.getElementById('services-grid');
    grid.innerHTML = allServices.map(s => `
      <div class="card">
        <div class="card-header">
          <div class="card-title" style="color:#fff;">${escapeHtml(s.name)}</div>
          <span class="pill ${s.status === 'running' ? 'active' : 'stopped'}">${escapeHtml(s.status)}</span>
        </div>
        <div class="prop-row"><strong>ID:</strong> <code style="color:var(--blue)">${escapeHtml(s.id)}</code></div>
        <div class="prop-row"><strong>Subsystem:</strong> ${escapeHtml(s.subsystem || '-')}</div>
        <div class="prop-row"><strong>Cadence:</strong> ${escapeHtml(s.cadence || '-')}</div>
        <div class="prop-row" style="color:#e5e7eb; margin-top:0.3rem;">${escapeHtml(s.desc || '')}</div>
        <div class="card-actions">
          <button class="btn-sm" onclick="restartService('${escapeHtml(s.id)}')">🔄 Restart Service</button>
        </div>
      </div>
    `).join('');
  } catch (e) {
    console.error('Failed loading services:', e);
  }
}

async function restartService(id) {
  if (!confirm(`Restart service ${id}?`)) return;
  try {
    const res = await fetch(`/api/noob/${currentNoob}/services/${id}/restart`, { method: 'POST' });
    const data = await res.json();
    if (data.ok) {
      alert(`Service ${id} restarted successfully.`);
      loadServices();
    } else {
      alert(`Failed restarting ${id}: ${data.stderr || data.error || 'Unknown error'}`);
    }
  } catch (e) {
    alert('Restart request failed: ' + e);
  }
}

async function loadTools() {
  try {
    const res = await fetch(`/api/noob/${currentNoob}/tools`);
    const data = await res.json();
    allTools = data.tools || [];
    document.getElementById('count-tools').textContent = allTools.length;
    renderTools();
  } catch (e) {
    console.error('Failed loading tools:', e);
  }
}

function renderTools() {
  const query = document.getElementById('search-tools').value.toLowerCase();
  const filtered = allTools.filter(t => !query || [t.name, t.description].join(' ').toLowerCase().includes(query));

  const grid = document.getElementById('tools-grid');
  grid.innerHTML = filtered.map(t => `
    <div class="card">
      <div class="card-header">
        <div class="card-title" style="color:var(--accent);">${escapeHtml(t.name)}</div>
        ${t.is_sense ? '<span class="pill tool-reflex">★ SENSE REFLEX</span>' : '<span class="pill" style="background:#1e293b; color:#94a3b8;">CHAT ONLY</span>'}
      </div>
      <div class="prop-row" style="color:#f3f4f6; margin:0.3rem 0;">${escapeHtml(t.description || '-')}</div>
      ${t.properties && t.properties.length ? `<div class="prop-row"><strong>Args:</strong> <code style="color:var(--blue)">${escapeHtml(t.properties.join(', '))}</code></div>` : '<div class="prop-row"><strong>Args:</strong> <em>none (accepts empty {})</em></div>'}
      <div class="prop-row"><strong>Timeout:</strong> ${t.timeout_s || 15}s</div>
    </div>
  `).join('');
}

document.getElementById('search-tools').addEventListener('input', renderTools);

function updateOverview() {
  const conf = { lynx: 'OnePlus Nord 3', iris: 'ESP32-S3', rose: 'Syra Station', lolth: 'Spiderbot', nexus: 'Nexus Core' }[currentNoob] || currentNoob;
  const bar = document.getElementById('overview-bar');
  const runningCount = allServices.filter(s => s.status === 'running').length;
  bar.innerHTML = `
    <div class="stat-card">
      <div class="lbl">Selected Noob</div>
      <div class="val">${escapeHtml(currentNoob.toUpperCase())} <small style="font-size:0.8rem; font-weight:400; color:var(--text-muted)">(${conf})</small></div>
    </div>
    <div class="stat-card">
      <div class="lbl">Senses Patterns</div>
      <div class="val" style="color:var(--accent);">${allPatterns.length}</div>
    </div>
    <div class="stat-card">
      <div class="lbl">Sensory Services</div>
      <div class="val" style="color:var(--green);">${runningCount} / ${allServices.length} Active</div>
    </div>
    <div class="stat-card">
      <div class="lbl">Available Tools</div>
      <div class="val" style="color:var(--blue);">${allTools.length}</div>
    </div>
  `;
}

// Modal management
function openPatternModal(pattern = null) {
  document.getElementById('modal-pattern-title').textContent = pattern ? 'Edit Pattern' : 'Add New Pattern';
  document.getElementById('pat-id').value = pattern ? pattern.id : '';
  document.getElementById('pat-id').readOnly = !!pattern;
  document.getElementById('pat-sense').value = pattern?.match?.sense || '';
  document.getElementById('pat-event').value = pattern?.match?.event || '';
  document.getElementById('pat-template').value = pattern?.template || '';
  document.getElementById('pat-message').value = pattern?.message || '';
  document.getElementById('pat-regex').value = pattern?.regex || '';
  document.getElementById('pat-cooldown').value = pattern?.cooldown_s || 0.0;
  document.getElementById('pat-tonoob').value = pattern?.to_noob !== false ? 'true' : 'false';
  document.getElementById('pattern-modal').classList.add('open');
}

function editPattern(id) {
  const p = allPatterns.find(x => x.id === id);
  if (p) openPatternModal(p);
}

function closeModal(id) {
  document.getElementById(id).classList.remove('open');
}

async function savePattern(e) {
  e.preventDefault();
  const id = document.getElementById('pat-id').value.trim();
  const sense = document.getElementById('pat-sense').value.trim();
  const event = document.getElementById('pat-event').value.trim();
  const template = document.getElementById('pat-template').value.trim();
  const message = document.getElementById('pat-message').value.trim() || template;
  const regex = document.getElementById('pat-regex').value.trim();
  const cooldown = parseFloat(document.getElementById('pat-cooldown').value) || 0.0;
  const to_noob = document.getElementById('pat-tonoob').value === 'true';

  const pattern = {
    id,
    match: { sense, event },
    template,
    message,
    cooldown_s: cooldown,
    to_noob,
    hits: 0,
    origin: 'gui_editor',
    examples: { must: [], must_not: [] }
  };
  if (regex) pattern.regex = regex;

  try {
    const res = await fetch(`/api/noob/${currentNoob}/senses_db/pattern`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: jsonStringify({ pattern })
    });
    const data = await res.json();
    if (data.ok) {
      closeModal('pattern-modal');
      await loadSensesDB();
    } else {
      alert('Failed saving pattern: ' + (data.error || data.message));
    }
  } catch (err) {
    alert('Save failed: ' + err);
  }
}

async function deletePattern(id) {
  if (!confirm(`Are you sure you want to delete pattern '${id}'?`)) return;
  try {
    const res = await fetch(`/api/noob/${currentNoob}/senses_db/pattern/${id}`, { method: 'DELETE' });
    const data = await res.json();
    if (data.ok) {
      await loadSensesDB();
    } else {
      alert('Delete failed: ' + (data.error || data.message));
    }
  } catch (err) {
    alert('Delete request failed: ' + err);
  }
}

function openTestModal() {
  const sel = document.getElementById('test-pattern-select');
  sel.innerHTML = allPatterns.map(p => `<option value="${p.id}">${p.id} (${p.match?.sense}:${p.match?.event})</option>`).join('');
  document.getElementById('test-result-box').style.display = 'none';
  document.getElementById('tester-modal').classList.add('open');
}

function testSpecificPattern(id) {
  openTestModal();
  document.getElementById('test-pattern-select').value = id;
}

async function runLiveTest() {
  const patId = document.getElementById('test-pattern-select').value;
  const line = document.getElementById('test-line-input').value.trim();
  const pattern = allPatterns.find(p => p.id === patId);
  const outBox = document.getElementById('test-result-box');

  if (!line || !pattern) {
    alert('Please enter a test line and select a pattern.');
    return;
  }

  try {
    const res = await fetch(`/api/noob/${currentNoob}/senses_db/test`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: jsonStringify({ pattern, line })
    });
    const data = await res.json();
    outBox.style.display = 'block';
    if (data.matched) {
      outBox.className = 'test-res ok';
      outBox.innerHTML = `
        <strong>MATCH SUCCESS!</strong><br>
        <strong>Rendered Observation:</strong> "${escapeHtml(data.rendered_message)}"<br>
        <strong>Extracted Groups:</strong> <code>${escapeHtml(JSON.stringify(data.extracted_groups))}</code>
      `;
    } else {
      outBox.className = 'test-res fail';
      outBox.innerHTML = `<strong>NO MATCH:</strong> ${escapeHtml(data.reason || data.error || 'Match conditions not satisfied')}`;
    }
  } catch (e) {
    outBox.style.display = 'block';
    outBox.className = 'test-res fail';
    outBox.textContent = 'Test failed: ' + e;
  }
}

function jsonStringify(obj) { return JSON.stringify(obj); }
function escapeHtml(s) {
  if (!s) return '';
  return String(s).replace(/&/g, '&amp;').replace(/</g, '&lt;').replace(/>/g, '&gt;').replace(/"/g, '&quot;');
}

let currentAutonomyConfig = null;

async function loadAutonomyConfig() {
  const statusMsg = document.getElementById('auto-status-msg');
  if (statusMsg) statusMsg.textContent = '';
  const titleEl = document.getElementById('auto-title');
  const subEl = document.getElementById('auto-subtitle');
  if (titleEl) titleEl.textContent = `⚡ Autonomy Loop Configuration (${currentNoob.toUpperCase()})`;
  if (subEl) subEl.textContent = `Chunking window, volume bounds, and priority triggers for ${currentNoob}.`;

  try {
    const res = await fetch(`/api/noob/${currentNoob}/autonomy_config`);
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || 'Failed loading config');

    currentAutonomyConfig = data.config;
    const t = data.triggers || {};

    // Timed
    document.getElementById('auto-window-s').value = t.window_s ?? 20;
    document.getElementById('auto-silence-s').value = t.silence_s ?? 900;
    document.getElementById('auto-heartbeat-s').value = t.heartbeat_s ?? 300;
    document.getElementById('auto-interval-s').value = t.interval_s ?? 1.0;

    // Lines / Volume
    document.getElementById('auto-max-lines').value = t.max_lines ?? 15;
    document.getElementById('auto-max-chunk-lines').value = t.max_chunk_lines ?? 200;
    document.getElementById('auto-max-bytes').value = t.max_bytes ?? 32768;
    document.getElementById('auto-volume-resets-priority').checked = Boolean(t.volume_resets_priority);

    // Priority
    document.getElementById('auto-priority-mode').value = t.priority_mode || 'sum';
    document.getElementById('auto-priority-threshold').value = t.priority_threshold ?? 20;
    document.getElementById('auto-uniform-priority').value = t.uniform_priority ?? 20;
    document.getElementById('auto-carry-priority').checked = Boolean(t.carry_priority);

    // Harness
    document.getElementById('auto-max-per-hour').value = t.max_per_hour ?? 30;
    document.getElementById('auto-combine').checked = Boolean(t.combine);
    document.getElementById('auto-async-aigel').checked = Boolean(t.async_aigel);
    document.getElementById('auto-aigel-enabled').checked = Boolean(t.aigel_enabled);

    // Daemon restart toggle: checked for Lynx
    document.getElementById('auto-restart-daemon').checked = (currentNoob === 'lynx');
  } catch (err) {
    console.error('Error loading autonomy config:', err);
    if (statusMsg) {
      statusMsg.style.color = 'var(--red)';
      statusMsg.textContent = 'Failed to load autonomy configuration: ' + err.message;
    }
  }
}

function applyAutonomyPreset(name) {
  if (name === 'fast') {
    document.getElementById('auto-window-s').value = 20;
    document.getElementById('auto-max-lines').value = 15;
    document.getElementById('auto-priority-mode').value = 'sum';
    document.getElementById('auto-priority-threshold').value = 20;
    document.getElementById('auto-uniform-priority').value = 20;
    document.getElementById('auto-carry-priority').checked = false;
    document.getElementById('auto-volume-resets-priority').checked = true;
  } else if (name === 'relaxed') {
    document.getElementById('auto-window-s').value = 60;
    document.getElementById('auto-max-lines').value = 20;
    document.getElementById('auto-priority-mode').value = 'sum';
    document.getElementById('auto-priority-threshold').value = 40;
    document.getElementById('auto-uniform-priority').value = 0;
    document.getElementById('auto-carry-priority').checked = true;
    document.getElementById('auto-volume-resets-priority').checked = true;
  } else if (name === 'batch') {
    document.getElementById('auto-window-s').value = 120;
    document.getElementById('auto-max-lines').value = 30;
    document.getElementById('auto-priority-mode').value = 'sum';
    document.getElementById('auto-priority-threshold').value = 50;
    document.getElementById('auto-uniform-priority').value = 20;
    document.getElementById('auto-carry-priority').checked = false;
    document.getElementById('auto-volume-resets-priority').checked = true;
  }
}

async function saveAutonomyConfig(event) {
  if (event) event.preventDefault();
  const statusMsg = document.getElementById('auto-status-msg');
  const btn = document.getElementById('btn-save-autonomy');
  btn.disabled = true;
  btn.textContent = 'Saving...';
  statusMsg.textContent = '';

  const payload = {
    restart_service: document.getElementById('auto-restart-daemon').checked,
    window_s: parseFloat(document.getElementById('auto-window-s').value),
    silence_s: parseFloat(document.getElementById('auto-silence-s').value),
    heartbeat_s: parseFloat(document.getElementById('auto-heartbeat-s').value),
    interval_s: parseFloat(document.getElementById('auto-interval-s').value),
    max_lines: parseInt(document.getElementById('auto-max-lines').value, 10),
    max_chunk_lines: parseInt(document.getElementById('auto-max-chunk-lines').value, 10),
    max_bytes: parseInt(document.getElementById('auto-max-bytes').value, 10),
    volume_resets_priority: document.getElementById('auto-volume-resets-priority').checked,
    priority_mode: document.getElementById('auto-priority-mode').value,
    priority_threshold: parseInt(document.getElementById('auto-priority-threshold').value, 10),
    uniform_priority: parseInt(document.getElementById('auto-uniform-priority').value, 10),
    carry_priority: document.getElementById('auto-carry-priority').checked,
    max_per_hour: parseInt(document.getElementById('auto-max-per-hour').value, 10),
    combine: document.getElementById('auto-combine').checked,
    async_aigel: document.getElementById('auto-async-aigel').checked,
    aigel_enabled: document.getElementById('auto-aigel-enabled').checked,
  };

  try {
    const res = await fetch(`/api/noob/${currentNoob}/autonomy_config`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify(payload),
    });
    const data = await res.json();
    if (!data.ok) {
      throw new Error((data.errors && data.errors.join(', ')) || data.error || 'Failed saving');
    }
    statusMsg.style.color = 'var(--green)';
    statusMsg.textContent = '✓ Configuration saved successfully' + (data.restarted ? ' & daemon restarted' : '');
    await loadAutonomyConfig();
  } catch (err) {
    statusMsg.style.color = 'var(--red)';
    statusMsg.textContent = '✗ ' + err.message;
  } finally {
    btn.disabled = false;
    btn.textContent = '💾 Save & Apply Autonomy Config';
  }
}

let allPriorities = [];

function renderSourceBadges(sources) {
  if (!sources || !sources.length) return '';
  return sources.map(s => {
    if (s === 'db') return '<span class="badge" style="background:rgba(16,185,129,0.15); border:1px solid rgba(16,185,129,0.4); color:#10b981; font-size:0.65rem; padding:0.1rem 0.35rem; font-weight:700;" title="Defined in Senses DB (patterns.json)">🎯 DB</span>';
    if (s === 'code') return '<span class="badge" style="background:rgba(59,130,246,0.15); border:1px solid rgba(59,130,246,0.4); color:#3b82f6; font-size:0.65rem; padding:0.1rem 0.35rem; font-weight:700;" title="Scanned from Codebase Sensor Driver">⚙️ CODE</span>';
    if (s === 'live') return '<span class="badge" style="background:rgba(245,158,11,0.15); border:1px solid rgba(245,158,11,0.4); color:#f59e0b; font-size:0.65rem; padding:0.1rem 0.35rem; font-weight:700;" title="Observed in Live Stream">📡 LIVE</span>';
    return '';
  }).join(' ');
}

async function loadEventPriorities() {
  const statusMsg = document.getElementById('prio-status-msg');
  if (statusMsg) statusMsg.textContent = '';
  const titleEl = document.getElementById('prio-title');
  const subEl = document.getElementById('prio-subtitle');
  if (titleEl) titleEl.textContent = `📋 Sensory Event Priorities Table (${currentNoob.toUpperCase()})`;
  if (subEl) subEl.textContent = `Dynamically generated from Senses DB & Codebase sensors with live priority syncing for ${currentNoob}.`;

  try {
    const res = await fetch(`/api/noob/${currentNoob}/event_priorities`);
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || 'Failed loading priorities');

    allPriorities = data.events || [];
    document.getElementById('count-priorities').textContent = allPriorities.length;

    const breakdownEl = document.getElementById('prio-breakdown-badge');
    if (breakdownEl) {
      breakdownEl.textContent = `🎯 ${data.db_count || 0} in Senses DB • ⚙️ ${data.code_count || 0} in Code • 📡 ${data.live_count || 0} live`;
    }

    // Populate sense filter dropdown
    const senses = Array.from(new Set(allPriorities.map(e => e.sense).filter(Boolean))).sort();
    const filterSelect = document.getElementById('filter-prio-sense');
    if (filterSelect) {
      const prevVal = filterSelect.value;
      filterSelect.innerHTML = '<option value="">All Senses</option>' + senses.map(s => `<option value="${s}">${s}</option>`).join('');
      if (senses.includes(prevVal)) filterSelect.value = prevVal;
    }

    // Daemon restart toggle: checked for Lynx
    const restartToggle = document.getElementById('prio-restart-daemon');
    if (restartToggle) restartToggle.checked = (currentNoob === 'lynx');

    renderPrioritiesTable();
  } catch (err) {
    console.error('Error loading event priorities:', err);
    if (statusMsg) {
      statusMsg.style.color = 'var(--red)';
      statusMsg.textContent = 'Failed to load event priorities: ' + err.message;
    }
  }
}

function getUrgencyBadge(p) {
  if (p >= 40) return '<span class="badge" style="background:#ef4444; color:#fff; font-weight:700;">CRITICAL</span>';
  if (p >= 20) return '<span class="badge" style="background:#f97316; color:#fff; font-weight:700;">URGENT</span>';
  if (p >= 5) return '<span class="badge" style="background:#10b981; color:#fff; font-weight:600;">STANDARD</span>';
  if (p >= 1) return '<span class="badge" style="background:#3b82f6; color:#fff; font-weight:600;">INFO</span>';
  return '<span class="badge" style="background:#6b7280; color:#fff;">BACKGROUND</span>';
}

function renderPrioritiesTable() {
  const query = (document.getElementById('search-priorities')?.value || '').toLowerCase().trim();
  const filterSense = document.getElementById('filter-prio-sense')?.value || '';
  const filterSource = document.getElementById('filter-prio-source')?.value || '';
  const tbody = document.getElementById('priorities-table-body');
  if (!tbody) return;

  const filtered = allPriorities.filter(e => {
    if (filterSense && e.sense !== filterSense) return false;
    if (filterSource && (!e.sources || !e.sources.includes(filterSource))) return false;
    if (query) {
      const matchSense = e.sense?.toLowerCase().includes(query);
      const matchEvent = e.event?.toLowerCase().includes(query);
      const matchDesc = e.description?.toLowerCase().includes(query);
      if (!matchSense && !matchEvent && !matchDesc) return false;
    }
    return true;
  });

  document.getElementById('count-priorities').textContent = filtered.length;

  if (filtered.length === 0) {
    tbody.innerHTML = `<tr><td colspan="6" style="padding:2rem; text-align:center; color:var(--text-muted);">No events found matching current filter.</td></tr>`;
    return;
  }

  tbody.innerHTML = filtered.map((e, idx) => {
    const origIdx = allPriorities.indexOf(e);
    return `
      <tr style="border-bottom:1px solid rgba(255,255,255,0.05); transition:background 0.15s;" onmouseover="this.style.background='rgba(255,255,255,0.02)'" onmouseout="this.style.background='transparent'">
        <td style="padding:0.6rem 1rem;">
          <span class="badge" style="background:rgba(0,255,213,0.15); color:var(--accent); font-weight:600;">${escapeHtml(e.sense)}</span>
        </td>
        <td style="padding:0.6rem 1rem;">
          <div style="display:flex; align-items:center; gap:0.4rem; flex-wrap:wrap;">
            <code style="color:#fff; font-weight:600; font-size:0.95em;">${escapeHtml(e.event)}</code>
            ${renderSourceBadges(e.sources)}
          </div>
        </td>
        <td style="padding:0.6rem 1rem; color:var(--text-muted);">
          ${escapeHtml(e.description || '')}
        </td>
        <td style="padding:0.6rem 1rem;">
          <div style="display:flex; align-items:center; gap:0.4rem;">
            <span style="font-weight:700; color:var(--accent);">P</span>
            <input type="number" min="0" max="99" value="${e.priority}" 
                   class="form-control" style="width:70px; padding:0.3rem 0.5rem; text-align:center; font-weight:700;"
                   onchange="updateEventPriority(${origIdx}, this.value)">
          </div>
        </td>
        <td style="padding:0.6rem 1rem;" id="urgency-badge-${origIdx}">
          ${getUrgencyBadge(e.priority)}
        </td>
        <td style="padding:0.6rem 1rem; text-align:center;">
          <button class="btn-sm danger" onclick="deletePriorityRow(${origIdx})" title="Delete event">&times;</button>
        </td>
      </tr>
    `;
  }).join('');
}

function updateEventPriority(idx, val) {
  const p = Math.max(0, Math.min(99, parseInt(val, 10) || 0));
  if (allPriorities[idx]) {
    allPriorities[idx].priority = p;
    const badgeEl = document.getElementById(`urgency-badge-${idx}`);
    if (badgeEl) badgeEl.innerHTML = getUrgencyBadge(p);
  }
}

function deletePriorityRow(idx) {
  if (confirm(`Remove priority mapping for "${allPriorities[idx]?.sense}.${allPriorities[idx]?.event}"?`)) {
    allPriorities.splice(idx, 1);
    renderPrioritiesTable();
  }
}

function openAddEventModal() {
  document.getElementById('add-ev-sense').value = '';
  document.getElementById('add-ev-name').value = '';
  document.getElementById('add-ev-desc').value = '';
  document.getElementById('add-ev-priority').value = '20';
  document.getElementById('add-event-modal').classList.add('open');
}

function submitAddEventPriority(e) {
  if (e) e.preventDefault();
  const sense = document.getElementById('add-ev-sense').value.trim().toLowerCase();
  const event = document.getElementById('add-ev-name').value.trim().toLowerCase();
  const desc = document.getElementById('add-ev-desc').value.trim();
  const priority = parseInt(document.getElementById('add-ev-priority').value, 10) || 20;

  if (!sense || !event) {
    alert('Sense and Event Name are required');
    return;
  }

  const existing = allPriorities.find(ev => ev.sense === sense && ev.event === event);
  if (existing) {
    existing.priority = priority;
    existing.description = desc;
  } else {
    allPriorities.unshift({
      sense, event, priority, description: desc, default_priority: priority
    });
  }

  closeModal('add-event-modal');
  renderPrioritiesTable();
}

function applyPriorityPreset(name) {
  if (name === 'interactive') {
    allPriorities.forEach(e => {
      if (['touch', 'hearing'].includes(e.sense)) e.priority = 20;
      else if (e.sense === 'camera' && e.event.includes('person')) e.priority = 15;
      else if (e.sense === 'camera') e.priority = 1;
      else if (['alarm', 'critical'].some(k => e.event.includes(k))) e.priority = 40;
    });
  } else if (name === 'balanced') {
    allPriorities.forEach(e => {
      if (e.event === 'speech') e.priority = 20;
      else if (e.sense === 'touch') e.priority = 10;
      else if (e.sense === 'camera') e.priority = 1;
      else if (e.event.includes('link.down')) e.priority = 10;
      else if (e.event.includes('critical')) e.priority = 30;
      else if (e.event.includes('sample')) e.priority = 0;
    });
  } else if (name === 'quiet') {
    allPriorities.forEach(e => {
      if (e.event.includes('critical') || e.event.includes('alarm')) e.priority = 20;
      else e.priority = Math.min(5, e.priority);
    });
  } else if (name === 'default') {
    allPriorities.forEach(e => {
      e.priority = e.default_priority ?? 1;
    });
  }
  renderPrioritiesTable();
}

async function saveEventPriorities() {
  const statusMsg = document.getElementById('prio-status-msg');
  const btn = document.getElementById('btn-save-priorities');
  btn.disabled = true;
  btn.textContent = 'Saving...';
  statusMsg.textContent = '';

  const restart = document.getElementById('prio-restart-daemon').checked;

  try {
    const res = await fetch(`/api/noob/${currentNoob}/event_priorities`, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({
        events: allPriorities,
        restart_service: restart
      })
    });
    const data = await res.json();
    if (!data.ok) throw new Error(data.error || 'Failed saving event priorities');

    statusMsg.style.color = 'var(--green)';
    statusMsg.textContent = `✓ ${data.count} event priorities saved successfully` + (data.restarted ? ' & services restarted' : '');
    await loadEventPriorities();
  } catch (err) {
    statusMsg.style.color = 'var(--red)';
    statusMsg.textContent = '✗ ' + err.message;
  } finally {
    btn.disabled = false;
    btn.textContent = '💾 Save & Apply Event Priorities';
  }
}

// ----------------------------------------------------------------------
// Real-Time Sensory Output Stream Logic
// ----------------------------------------------------------------------
let streamInterval = null;
let streamPaused = false;
let streamMode = 'raw';
let streamLines = [];

function setStreamMode(mode) {
  streamMode = mode;
  const rawBtn = document.getElementById('stream-mode-raw');
  const transBtn = document.getElementById('stream-mode-trans');
  if (rawBtn && transBtn) {
    if (mode === 'raw') {
      rawBtn.style.background = 'var(--accent)';
      rawBtn.style.color = '#000';
      transBtn.style.background = 'transparent';
      transBtn.style.color = 'var(--text-muted)';
    } else {
      transBtn.style.background = 'var(--accent)';
      transBtn.style.color = '#000';
      rawBtn.style.background = 'transparent';
      rawBtn.style.color = 'var(--text-muted)';
    }
  }
  pollSensoryStream();
}

function toggleStreamPause() {
  streamPaused = !streamPaused;
  const btn = document.getElementById('btn-stream-toggle');
  const ind = document.getElementById('stream-live-indicator');
  const dot = document.getElementById('stream-live-dot');
  const txt = document.getElementById('stream-live-text');
  if (streamPaused) {
    if (btn) btn.textContent = '▶ Resume';
    if (ind) {
      ind.style.borderColor = '#f59e0b';
      ind.style.background = 'rgba(245,158,11,0.15)';
      ind.style.color = '#f59e0b';
    }
    if (dot) {
      dot.style.background = '#f59e0b';
      dot.style.animation = 'none';
    }
    if (txt) txt.textContent = 'PAUSED';
  } else {
    if (btn) btn.textContent = '⏸ Pause';
    if (ind) {
      ind.style.borderColor = '#10b981';
      ind.style.background = 'rgba(16,185,129,0.15)';
      ind.style.color = '#10b981';
    }
    if (dot) {
      dot.style.background = '#10b981';
      dot.style.animation = 'pulse-dot 1.8s infinite ease-in-out';
    }
    if (txt) txt.textContent = 'LIVE';
    pollSensoryStream();
  }
}

function clearStreamLog() {
  streamLines = [];
  renderSensoryStream();
}

function filterPriorityTableTo(sense, event) {
  const searchInput = document.getElementById('search-priorities');
  if (searchInput) {
    searchInput.value = event || sense || '';
    renderPrioritiesTable();
    searchInput.scrollIntoView({ behavior: 'smooth', block: 'center' });
    searchInput.focus();
  }
}

async function pollSensoryStream() {
  if (streamPaused) return;
  const tabPrio = document.getElementById('tab-priorities');
  if (!tabPrio || tabPrio.style.display === 'none') return;

  try {
    const res = await fetch(`/api/noob/${currentNoob}/sensory_stream?tail=50&mode=${streamMode}`);
    if (!res.ok) return;
    const data = await res.json();
    if (!data.ok) return;

    streamLines = data.lines || [];
    const lastUp = document.getElementById('stream-last-updated');
    if (lastUp) {
      const d = new Date();
      lastUp.textContent = `Last poll: ${d.toTimeString().split(' ')[0]}.${String(d.getMilliseconds()).padStart(3, '0')}`;
    }
    renderSensoryStream();
  } catch (err) {
    console.error('Sensory stream poll error:', err);
  }
}

function renderSensoryStream() {
  const container = document.getElementById('stream-lines-container');
  const countBadge = document.getElementById('stream-count-badge');
  if (!container) return;

  const query = (document.getElementById('stream-filter-text')?.value || '').toLowerCase().trim();
  const prioFilter = document.getElementById('stream-filter-prio')?.value || '';

  const filtered = streamLines.filter(item => {
    if (prioFilter) {
      const p = item.prio;
      if (p === null || p === undefined) return false;
      if (prioFilter === 'critical' && p < 40) return false;
      if (prioFilter === 'urgent' && (p < 20 || p >= 40)) return false;
      if (prioFilter === 'standard' && (p < 5 || p >= 20)) return false;
      if (prioFilter === 'info' && p >= 5) return false;
    }
    if (query) {
      const rawText = (item.raw || JSON.stringify(item)).toLowerCase();
      if (!rawText.includes(query)) return false;
    }
    return true;
  });

  if (countBadge) {
    countBadge.textContent = `${filtered.length} lines`;
  }

  if (filtered.length === 0) {
    container.innerHTML = `<div style="padding:2rem; text-align:center; color:var(--text-muted); font-style:italic;">No sensory events received yet or matching filter.</div>`;
    return;
  }

  container.innerHTML = filtered.map(item => {
    let prioBadge = '';
    if (item.prio !== null && item.prio !== undefined) {
      const p = item.prio;
      let bg = '#6b7280';
      if (p >= 40) bg = '#ef4444';
      else if (p >= 20) bg = '#f97316';
      else if (p >= 5) bg = '#10b981';
      else if (p >= 1) bg = '#3b82f6';
      prioBadge = `<span class="badge" style="background:${bg}; color:#fff; font-weight:700; font-size:0.75rem; padding:0.1rem 0.4rem; min-width:32px; text-align:center;">P${p}</span>`;
    }

    const keyLabel = item.key || (item.sense ? `${item.sense}.${item.event}` : '');
    const keyHtml = keyLabel ? `<span style="color:var(--accent); font-weight:600; cursor:pointer;" onclick="filterPriorityTableTo('${escapeHtml(item.sense || '')}', '${escapeHtml(item.event || '')}')" title="Click to filter in table above">${escapeHtml(keyLabel)}</span>` : '';

    return `
      <div class="stream-line">
        <span style="color:#64748b; font-size:0.75rem; min-width:55px;">${escapeHtml(item.time || '')}</span>
        ${prioBadge}
        ${keyHtml}
        ${item.details ? `<span style="color:#94a3b8; font-size:0.8rem;">${escapeHtml(item.details)}</span>` : ''}
        ${item.description ? `<span style="color:#cbd5e1; margin-left:auto; font-style:italic;">${escapeHtml(item.description)}</span>` : ''}
        ${!item.key && !item.details && !item.description ? `<span style="color:#94a3b8;">${escapeHtml(item.raw || '')}</span>` : ''}
      </div>
    `;
  }).join('');

  if (document.getElementById('stream-autoscroll')?.checked) {
    const consoleEl = document.getElementById('stream-console');
    if (consoleEl) {
      consoleEl.scrollTop = consoleEl.scrollHeight;
    }
  }
}

function startStreamPolling() {
  if (streamInterval) clearInterval(streamInterval);
  pollSensoryStream();
  streamInterval = setInterval(pollSensoryStream, 1500);
}

function stopStreamPolling() {
  if (streamInterval) {
    clearInterval(streamInterval);
    streamInterval = null;
  }
}

window.onload = init;
</script>
</body>
</html>



"""


def main():
    parser = argparse.ArgumentParser(description="Noob Senses & Tools Manager GUI")
    parser.add_argument("--port", type=int, default=int(os.environ.get("SENSES_GUI_PORT", 5055)), help="Port to listen on (default: 5055)")
    parser.add_argument("--bind", default=os.environ.get("SENSES_GUI_BIND", "0.0.0.0"), help="Address to bind on (default: 0.0.0.0)")
    args = parser.parse_args()

    # Write standalone static index.html if not already present
    STATIC_DIR.mkdir(parents=True, exist_ok=True)
    index_p = STATIC_DIR / "index.html"
    index_p.write_text(DEFAULT_HTML, encoding="utf-8")

    server = ThreadingHTTPServer((args.bind, args.port), SensesGUIHandler)
    print(f"Noob Senses & Tools Manager GUI running on http://{args.bind}:{args.port}")
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        print("\nShutting down Senses GUI server.")
        server.server_close()


if __name__ == "__main__":
    main()
