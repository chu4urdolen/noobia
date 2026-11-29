"""Common Autonomy Configuration System for Noobia (common/autonomy/config.py).

Provides standard loading, validation, saving, and defaults for the
autonomy loop across all Noobs (Lynx, Iris, Rose, Bee, Nexus).

Covers the three primary chunk close triggers:
1. TIMED TRIGGER: window_s, silence_s, heartbeat_s, interval_s
2. VOLUME / NUMBER OF LINES TRIGGER: max_lines, max_chunk_lines, max_bytes, volume_resets_priority
3. PRIORITY TRIGGER: priority_threshold, priority_mode ('sum' vs 'legacy'), uniform_priority, carry_priority
"""

from __future__ import annotations

import copy
import json
import os
from dataclasses import asdict, dataclass, field
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

HERE = Path(__file__).resolve().parent
CONFIG_DIR = HERE / "config"
DEFAULT_CONFIG_PATH = CONFIG_DIR / "default.json"


@dataclass
class TriggerConfig:
    """The 3 sensory chunk triggers of the cognitive autonomy loop."""
    # 1. Timed Trigger
    window_s: float = 20.0          # Chunk collection window in seconds
    silence_s: float = 900.0        # Emit view.silent after silence_s
    heartbeat_s: float = 300.0      # Liveness heartbeat period in seconds
    interval_s: float = 1.0         # Main loop poll interval in seconds

    # 2. Number of lines / Volume Trigger
    max_lines: int = 15             # Max non-self-caused lines before volume close
    max_chunk_lines: int = 200      # Hard cap on lines in single chunk
    max_bytes: int = 32768          # Hard cap on bytes in single chunk
    volume_resets_priority: bool = True  # Volume close flushes carried priority lines

    # 3. Priority Trigger
    priority_threshold: int = 20    # Threshold value for priority trigger
    priority_mode: str = "sum"      # "sum" (sum of P values >= threshold) or "legacy" (count >= Pn)
    uniform_priority: int = 20      # Uniform priority override (0 = keep native Pn, 20 = normalize)
    carry_priority: bool = False    # Carry priority lines across timeouts

    def to_dict(self) -> Dict[str, Any]:
        return {
            "window_s": self.window_s,
            "max_lines": self.max_lines,
            "max_chunk_lines": self.max_chunk_lines,
            "max_bytes": self.max_bytes,
            "volume_resets_priority": self.volume_resets_priority,
            "uniform_priority": self.uniform_priority,
            "carry_priority": self.carry_priority,
            "priority_mode": self.priority_mode,
            "priority_threshold": self.priority_threshold,
        }


@dataclass
class HarnessConfig:
    heartbeat_s: float = 300.0
    silence_s: float = 900.0
    max_per_hour: int = 30
    queue_max: int = 20
    combine: bool = True
    async_aigel: bool = True

    def to_dict(self) -> Dict[str, Any]:
        return asdict(self)


def get_default_autonomy_config(noob_name: str = "default") -> Dict[str, Any]:
    """Return a baseline autonomy configuration dict for a Noob."""
    if DEFAULT_CONFIG_PATH.exists():
        try:
            with open(DEFAULT_CONFIG_PATH, "r", encoding="utf-8") as f:
                data = json.load(f)
                data["host"] = noob_name.lower()
                return data
        except Exception:
            pass

    # Built-in fallback
    return {
        "host": noob_name.lower(),
        "view": {
            "backend": "file",
            "log_file": f"/var/log/{noob_name.lower()}/messages",
        },
        "aigel": {
            "url": "http://192.168.100.106:112/api/v1/chunk",
            "hmac_secret_file": f"/etc/noobia/aigel-{noob_name.lower()}.secret",
            "enabled": False,
        },
        "adapter": {
            "path": f"/usr/local/lib/noobia/{noob_name.lower()}",
            "spec": f"{noob_name.lower()}_aigel_adapter:{noob_name.capitalize()}Adapter",
            "state_dir": f"/var/lib/noobia/autonomy/{noob_name.lower()}-adapter",
        },
        "ranker": {
            "store_file": "/var/lib/noobia/autonomy/patterns.json",
            "store_capacity": 200,
            "active_capacity": 100,
        },
        "prioritizer": {
            "enabled": True,
            "map_file": "/var/lib/noobia/autonomy/priority_map.json",
            "sources": [],
        },
        "trigger": TriggerConfig().to_dict(),
        "harness": HarnessConfig().to_dict(),
        "kill_switch": "/etc/noobia/autonomy.disable",
        "interval_s": 1.0,
    }


def load_autonomy_config(noob_name: str, config_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Load configuration for a specific Noob by name.
    
    Checks config_dir / {name}.json first, then falls back to defaults.
    """
    cdir = config_dir or CONFIG_DIR
    target = cdir / f"{noob_name.lower()}.json"
    if target.exists():
        try:
            with open(target, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass

    return get_default_autonomy_config(noob_name)


def save_autonomy_config(noob_name: str, config: Dict[str, Any], config_dir: Optional[Path] = None) -> Path:
    """Save configuration for a Noob in the common autonomy config directory."""
    cdir = config_dir or CONFIG_DIR
    cdir.mkdir(parents=True, exist_ok=True)
    target = cdir / f"{noob_name.lower()}.json"
    with open(target, "w", encoding="utf-8") as f:
        json.dump(config, f, indent=2)
        f.write("\n")
    return target


def validate_autonomy_config(config: Dict[str, Any]) -> Tuple[bool, List[str]]:
    """Validate completeness and sanity of an autonomy configuration."""
    errors = []
    if not isinstance(config, dict):
        return False, ["Configuration must be a JSON object"]

    host = config.get("host")
    if not host or not isinstance(host, str):
        errors.append("Missing or invalid 'host' string")

    # Trigger validations
    trigger = config.get("trigger", {})
    if not isinstance(trigger, dict):
        errors.append("'trigger' must be a dictionary")
    else:
        # Timed
        window_s = trigger.get("window_s")
        if window_s is not None:
            try:
                w = float(window_s)
                if w <= 0 or w > 3600:
                    errors.append(f"trigger.window_s must be between 0.1 and 3600 (got {w})")
            except (ValueError, TypeError):
                errors.append("trigger.window_s must be a valid number")

        # Lines / Volume
        max_lines = trigger.get("max_lines")
        if max_lines is not None:
            try:
                m = int(max_lines)
                if m < 1 or m > 1000:
                    errors.append(f"trigger.max_lines must be between 1 and 1000 (got {m})")
            except (ValueError, TypeError):
                errors.append("trigger.max_lines must be an integer")

        # Priority
        pmode = trigger.get("priority_mode", "sum")
        if pmode not in ("sum", "legacy"):
            errors.append(f"trigger.priority_mode must be 'sum' or 'legacy' (got '{pmode}')")

        pthresh = trigger.get("priority_threshold")
        if pthresh is not None:
            try:
                pt = int(pthresh)
                if pt < 1 or pt > 1000:
                    errors.append(f"trigger.priority_threshold must be between 1 and 1000 (got {pt})")
            except (ValueError, TypeError):
                errors.append("trigger.priority_threshold must be an integer")

    return len(errors) == 0, errors


def extract_trigger_config(config: Dict[str, Any]) -> Dict[str, Any]:
    """Extract and normalize all trigger fields from an autonomy config."""
    t = config.get("trigger", {})
    h = config.get("harness", {})
    return {
        # Timed trigger
        "window_s": float(t.get("window_s", 20.0)),
        "silence_s": float(h.get("silence_s", 900.0)),
        "heartbeat_s": float(h.get("heartbeat_s", 300.0)),
        "interval_s": float(config.get("interval_s", 1.0)),

        # Number of lines / Volume trigger
        "max_lines": int(t.get("max_lines", 15)),
        "max_chunk_lines": int(t.get("max_chunk_lines", 200)),
        "max_bytes": int(t.get("max_bytes", 32768)),
        "volume_resets_priority": bool(t.get("volume_resets_priority", True)),

        # Priority trigger
        "priority_threshold": int(t.get("priority_threshold", 20)),
        "priority_mode": str(t.get("priority_mode", "sum")),
        "uniform_priority": int(t.get("uniform_priority", 20)),
        "carry_priority": bool(t.get("carry_priority", False)),

        # Additional harness
        "combine": bool(h.get("combine", True)),
        "async_aigel": bool(h.get("async_aigel", True)),
        "max_per_hour": int(h.get("max_per_hour", 30)),
        "aigel_enabled": bool(config.get("aigel", {}).get("enabled", False)),
    }


def update_trigger_config(config: Dict[str, Any], trigger_updates: Dict[str, Any]) -> Dict[str, Any]:
    """Apply updated trigger values into a full autonomy config dict."""
    cfg = copy.deepcopy(config)
    if "trigger" not in cfg or not isinstance(cfg["trigger"], dict):
        cfg["trigger"] = {}
    if "harness" not in cfg or not isinstance(cfg["harness"], dict):
        cfg["harness"] = {}
    if "aigel" not in cfg or not isinstance(cfg["aigel"], dict):
        cfg["aigel"] = {}

    # Timed
    if "window_s" in trigger_updates:
        cfg["trigger"]["window_s"] = float(trigger_updates["window_s"])
    if "interval_s" in trigger_updates:
        cfg["interval_s"] = float(trigger_updates["interval_s"])
    if "silence_s" in trigger_updates:
        cfg["harness"]["silence_s"] = float(trigger_updates["silence_s"])
    if "heartbeat_s" in trigger_updates:
        cfg["harness"]["heartbeat_s"] = float(trigger_updates["heartbeat_s"])

    # Lines / volume
    if "max_lines" in trigger_updates:
        cfg["trigger"]["max_lines"] = int(trigger_updates["max_lines"])
    if "max_chunk_lines" in trigger_updates:
        cfg["trigger"]["max_chunk_lines"] = int(trigger_updates["max_chunk_lines"])
    if "max_bytes" in trigger_updates:
        cfg["trigger"]["max_bytes"] = int(trigger_updates["max_bytes"])
    if "volume_resets_priority" in trigger_updates:
        cfg["trigger"]["volume_resets_priority"] = bool(trigger_updates["volume_resets_priority"])

    # Priority
    if "priority_threshold" in trigger_updates:
        cfg["trigger"]["priority_threshold"] = int(trigger_updates["priority_threshold"])
    if "priority_mode" in trigger_updates:
        cfg["trigger"]["priority_mode"] = str(trigger_updates["priority_mode"])
    if "uniform_priority" in trigger_updates:
        cfg["trigger"]["uniform_priority"] = int(trigger_updates["uniform_priority"])
    if "carry_priority" in trigger_updates:
        cfg["trigger"]["carry_priority"] = bool(trigger_updates["carry_priority"])

    # Harness & Aigel
    if "combine" in trigger_updates:
        cfg["harness"]["combine"] = bool(trigger_updates["combine"])
    if "async_aigel" in trigger_updates:
        cfg["harness"]["async_aigel"] = bool(trigger_updates["async_aigel"])
    if "max_per_hour" in trigger_updates:
        cfg["harness"]["max_per_hour"] = int(trigger_updates["max_per_hour"])
    if "aigel_enabled" in trigger_updates:
        cfg["aigel"]["enabled"] = bool(trigger_updates["aigel_enabled"])

    return cfg


EVENT_PRIORITIES_PATH = CONFIG_DIR / "event_priorities.json"


def load_event_priorities(noob_name: str = "default", config_dir: Optional[Path] = None) -> Dict[str, Any]:
    """Load the event priorities dictionary for a Noob."""
    cdir = config_dir or CONFIG_DIR
    target = cdir / f"{noob_name.lower()}_priorities.json"
    if target.exists():
        try:
            with open(target, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass

    # Fallback to shared event_priorities.json
    shared = cdir / "event_priorities.json"
    if shared.exists():
        try:
            with open(shared, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception:
            pass

    return {"version": 1, "events": []}


def save_event_priorities(noob_name: str, priorities_data: Dict[str, Any], config_dir: Optional[Path] = None) -> Path:
    """Save event priorities for a Noob."""
    cdir = config_dir or CONFIG_DIR
    cdir.mkdir(parents=True, exist_ok=True)
    target = cdir / f"{noob_name.lower()}_priorities.json"
    with open(target, "w", encoding="utf-8") as f:
        json.dump(priorities_data, f, indent=2)
        f.write("\n")
    # Also update shared if noob_name in ('default', 'lynx')
    if noob_name.lower() in ("default", "lynx"):
        shared = cdir / "event_priorities.json"
        try:
            with open(shared, "w", encoding="utf-8") as f:
                json.dump(priorities_data, f, indent=2)
                f.write("\n")
        except Exception:
            pass
    return target


def get_event_priorities_dict(noob_name: str = "default") -> Dict[str, int]:
    """Return flat map of 'sense.event' -> priority integer."""
    data = load_event_priorities(noob_name)
    result = {}
    for ev in data.get("events", []):
        s = ev.get("sense", "").strip()
        e = ev.get("event", "").strip()
        p = ev.get("priority")
        if s and e and isinstance(p, (int, float)):
            result[f"{s}.{e}"] = int(p)
    return result
