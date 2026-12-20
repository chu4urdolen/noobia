"""One Noob, one config: the common loader for autonomy and continuity (HARNESS.md).

Every part of a Noob (the autonomy daemon, the agent, memory boot, senses,
tools) asks this module instead of parsing files itself:

    from autonomy.noob import Noob          # on a Noob (package at /usr/local/lib/noobia)
    noob = Noob.load()                      # /etc/noobia/noob.json, or $NOOB_CONFIG
    noob.url("brain")                       # 'http://192.168.100.106:8080/v1'
    noob.brain_backends(private=True)       # inference, Nexus then local, never cloud
    noob.autonomy_config()                  # what autonomyd needs (old autonomy.json shape)
    noob.memory_db                          # the one continuity database

The config names services by a contact-book machine ("Nexus:8080/v1") or
"local", never by IP; contacts.py resolves names, so an address changes in one
place for every Noob. Missing keys take defaults.

Until a Noob's noob.json is version 2, load() assembles the same view from the
files Lynx uses today (noob.json v1 profile, autonomy.json, brain.json), so
callers can switch to this loader before the files are migrated.
"""

from __future__ import annotations

from dataclasses import dataclass, field
import json
import os
from pathlib import Path
import re
from typing import Any
from urllib.parse import urlparse

try:  # package import on a Noob (autonomy.noob) or common.autonomy.noob on Nexus
    from . import contacts
except ImportError:  # direct import from this folder
    import contacts  # type: ignore

CONFIG_PATH = Path("/etc/noobia/noob.json")
LEGACY_AUTONOMY = Path("/etc/noobia/autonomy.json")
LEGACY_BRAIN_DIRS = ("/etc/{name}/brain.json", "/etc/noobia/brain.json")
PRIVATE_TIERS = ("nexus", "local")
SERVICE = re.compile(r"^(?P<machine>[A-Za-z][\w-]*):(?P<port>\d{1,5})(?P<path>/\S*)?$")


def aigel_chunk_url(base: str | None) -> str:
    """Accept both a service root and the full legacy Aigel endpoint."""
    if not base:
        return ""
    base = base.rstrip("/")
    return base if base.endswith("/api/v1/chunk") else f"{base}/api/v1/chunk"

DEFAULTS: dict[str, Any] = {
    "version": 2,
    "timezone": "Europe/Sofia",
    "home": "/var/lib/noobia",
    "agents_md": "/etc/noobia/AGENTS.md",
    "model": "qwen3.8:27b",
    "services": {"brain": ["Nexus:8080/v1", "local:11434/v1"], "aigel": "Nexus:112"},
    "keys": {},
    "mcp": {},
    "logs": {"view": "/var/log/messages"},
    "autonomy": {},
    "senses": [],
    "tools": {},
}


def _merge(base: dict, over: dict) -> dict:
    out = dict(base)
    for key, value in over.items():
        out[key] = _merge(out[key], value) if isinstance(value, dict) and isinstance(out.get(key), dict) else value
    return out


@dataclass
class Noob:
    name: str
    config: dict = field(default_factory=dict)
    source: str = ""          # which file(s) it came from, for honest reports

    # -- loading ---------------------------------------------------------------------
    @classmethod
    def load(cls, path: str | Path | None = None) -> "Noob":
        path = Path(path or os.environ.get("NOOB_CONFIG", str(CONFIG_PATH)))
        data = json.loads(path.read_text(encoding="utf-8")) if path.is_file() else {}
        if data.get("version") == 2:
            return cls.from_v2(data, source=str(path))
        return cls.from_legacy(data, path)

    @classmethod
    def from_v2(cls, data: dict, source: str = "") -> "Noob":
        """A version-2 noob.json already read (e.g. fetched from the Noob's machine)."""
        name = data.get("name") or os.environ.get("NOOB_NAME") or "noob"
        return cls(name, _merge(DEFAULTS, data), source=source)

    @classmethod
    def from_legacy(cls, profile: dict, path: Path, autonomy_path: Path = LEGACY_AUTONOMY,
                    brain_path: Path | None = None) -> "Noob":
        """The v2 view of a Noob still on noob.json v1 + autonomy.json + brain.json."""
        name = profile.get("name") or os.environ.get("NOOB_NAME") or "noob"
        sources = [str(path)] if path.is_file() else []
        autonomy = json.loads(autonomy_path.read_text(encoding="utf-8")) if autonomy_path.is_file() else {}
        if autonomy:
            sources.append(str(autonomy_path))
        brain_file = brain_path or next((Path(p.format(name=name)) for p in LEGACY_BRAIN_DIRS
                                         if Path(p.format(name=name)).is_file()), None)
        brain = json.loads(brain_file.read_text(encoding="utf-8")) if brain_file else {}
        if brain:
            sources.append(str(brain_file))
        memory = profile.get("memory") or {}
        config: dict[str, Any] = {
            "version": 2, "name": name,
            "timezone": profile.get("timezone", DEFAULTS["timezone"]),
            "agents_md": memory.get("agents_md", DEFAULTS["agents_md"]),
            "senses": profile.get("senses", []),
            "tools": {"dir": profile["tool_dir"]} if profile.get("tool_dir") else {},
            "services": {}, "keys": {},
            "autonomy": {k: autonomy[k] for k in ("adapter", "ranker", "prioritizer", "trigger", "harness",
                                                  "kill_switch", "interval_s") if k in autonomy},
            "legacy": {"memory": memory, "paths": profile.get("paths", {})},
        }
        if memory.get("notes_db"):
            config["home"] = str(Path(memory["notes_db"]).parent.parent)
        if autonomy.get("view", {}).get("log_file"):
            config["logs"] = {"view": autonomy["view"]["log_file"]}
        aigel = autonomy.get("aigel") or {}
        if aigel.get("url"):
            config["services"]["aigel"] = _to_service(aigel["url"]) or aigel["url"]
            config["autonomy"]["aigel_enabled"] = bool(aigel.get("enabled", True))
        if aigel.get("hmac_secret_file"):
            config["keys"]["aigel"] = aigel["hmac_secret_file"]
        backends = brain.get("backends") or []
        if backends:
            config["services"]["brain"] = [_to_service(b["base_url"]) or b["base_url"] for b in backends
                                           if b.get("tier") in PRIVATE_TIERS or "openai.com" not in b.get("base_url", "")]
            config["services"]["cloud_brain"] = [b["base_url"] for b in backends if "openai.com" in b.get("base_url", "")]
            key = next((b.get("key_path") for b in backends if b.get("tier") == "nexus"), None)
            if key:
                config["keys"]["brain"] = key
            if brain.get("default_model"):
                config["model"] = brain["default_model"]
        return cls(name, _merge(DEFAULTS, config), source=" + ".join(sources) or "defaults")

    # -- identity and paths --------------------------------------------------------------
    @property
    def timezone(self) -> str:
        return self.config["timezone"]

    @property
    def home(self) -> Path:
        return Path(self.config["home"])

    @property
    def memory_db(self) -> Path:
        """The one continuity database (notes, life story, journal, conversation)."""
        return Path(self.config.get("memory_db") or self.home / "memory" / "memory.db")

    @property
    def agents_md(self) -> Path:
        return Path(self.config["agents_md"])

    def key(self, service: str) -> str | None:
        """The secret for a service, read from its key file (never stored in the config)."""
        path = self.config.get("keys", {}).get(service)
        if not path or not Path(path).is_file():
            return None
        return Path(path).read_text(encoding="utf-8").strip() or None

    # -- services, resolved through the contact book -----------------------------------
    def url(self, service: str, scheme: str = "http") -> str | None:
        value = self.config.get("services", {}).get(service)
        value = value[0] if isinstance(value, list) and value else value
        return resolve(value, scheme) if isinstance(value, str) else None

    def urls(self, service: str, scheme: str = "http") -> list[str]:
        value = self.config.get("services", {}).get(service) or []
        return [u for u in (resolve(v, scheme) for v in (value if isinstance(value, list) else [value])) if u]

    def brain_backends(self, private: bool = True) -> list[dict]:
        """Inference backends in order. private=True (memory, notes) never includes a cloud model."""
        found = []
        for entry in self.config.get("services", {}).get("brain") or []:
            match = SERVICE.match(entry) if isinstance(entry, str) else None
            tier = "local" if match and match["machine"].lower() == "local" else "nexus"
            url = resolve(entry)
            if url:
                keys = self.config.get("keys", {})
                found.append({"name": f"{tier}-brain", "tier": tier, "base_url": url, "model": self.config["model"],
                              "key_path": keys.get("brain") if tier == "nexus" else keys.get("local_brain")})
        if not private:
            keys = self.config.get("keys", {})
            for entry in self.config.get("services", {}).get("cloud_brain", []):
                if isinstance(entry, dict):
                    base_url = entry.get("base_url", "")
                    if not base_url:
                        continue
                    item = {
                        "name": str(entry.get("name") or "cloud"),
                        "tier": "cloud",
                        "base_url": base_url,
                        "model": entry.get("model") or self.config.get("cloud_model", ""),
                        "key_path": entry.get("key_path") or keys.get(entry.get("key") or "cloud_brain"),
                    }
                    for limit_key in ("daily_token_limit", "hourly_token_limit",
                                      "daily_request_limit", "hourly_request_limit",
                                      "minute_request_limit"):
                        if limit_key in entry:
                            item[limit_key] = max(0, int(entry[limit_key]))
                    found.append(item)
                elif isinstance(entry, str) and entry:
                    found.append({"name": "cloud", "tier": "cloud", "base_url": entry,
                                  "model": self.config.get("cloud_model", ""),
                                  "key_path": keys.get("cloud_brain")})
        return found

    # -- what each part needs -------------------------------------------------------------
    def autonomy_config(self) -> dict:
        """The config autonomyd runs on (the shape of today's autonomy.json)."""
        a = json.loads(json.dumps(self.config.get("autonomy") or {}))  # a copy: callers edit it
        aigel_url = self.url("aigel")
        out = {"host": self.name, "view": {"backend": "file", "log_file": self.config["logs"]["view"]},
               "aigel": {"url": aigel_chunk_url(aigel_url),
                         "hmac_secret_file": self.config.get("keys", {}).get("aigel", ""),
                         "enabled": bool(a.pop("aigel_enabled", bool(aigel_url)))}}
        out.update(a)
        return out

    @staticmethod
    def with_autonomy(v2: dict, autonomy: dict) -> dict:
        """A copy of a version-2 noob.json whose autonomy settings are `autonomy`
        (the autonomyd shape that autonomy_config() gives and the Senses manager edits).

        Services and keys stay as named in noob.json: an Aigel URL or secret path in
        `autonomy` never overwrites them with an IP, and only `aigel.enabled` is taken."""
        out = json.loads(json.dumps(v2))
        section = {k: v for k, v in autonomy.items() if k not in ("host", "view", "aigel")}
        if "enabled" in (autonomy.get("aigel") or {}):
            section["aigel_enabled"] = bool(autonomy["aigel"]["enabled"])
        out["autonomy"] = section
        log_file = (autonomy.get("view") or {}).get("log_file")
        if log_file:
            out.setdefault("logs", {})["view"] = log_file
        return out

    def to_v2(self) -> dict:
        """This Noob as a version-2 noob.json (what --write-v2 writes)."""
        cfg = {k: v for k, v in self.config.items() if k != "legacy"}
        legacy = self.config.get("legacy") or {}
        mem = legacy.get("memory") or {}
        keep = {k: mem[k] for k in ("seed", "effective", "argus_outbox") if mem.get(k)}
        if keep:
            cfg["memory"] = {**keep, **(cfg.get("memory") or {})}
        paths = {k: v for k, v in (legacy.get("paths") or {}).items() if k not in ("notes_db", "journal")}
        if paths:
            cfg["paths"] = paths  # stores not yet folded into memory.db (events, reflexes, jobs)
        return {"version": 2, "name": self.name, **{k: v for k, v in cfg.items() if k not in ("version", "name")}}

    def describe(self) -> dict:
        """What this Noob resolves to, for humans and tests (no secrets)."""
        return {"name": self.name, "source": self.source, "timezone": self.timezone, "home": str(self.home),
                "memory_db": str(self.memory_db), "agents_md": str(self.agents_md),
                "services": {s: self.urls(s) for s in self.config.get("services", {})},
                "brain": [{k: b[k] for k in ("name", "tier", "base_url")} for b in self.brain_backends()],
                "keys": {s: bool(self.key(s)) for s in self.config.get("keys", {})}}


def resolve(value: str, scheme: str = "http") -> str | None:
    """'Nexus:8080/v1' -> 'http://192.168.100.106:8080/v1' through the contact book; full URLs pass through."""
    if "://" in value:
        return value.rstrip("/")
    match = SERVICE.match(value)
    if not match:
        return None
    machine = match["machine"]
    if machine.lower() in ("local", "localhost"):
        host = "127.0.0.1"
    else:
        entry = contacts.get(machine)
        host = (entry or {}).get("ip")
        if not host:
            return None
    return f"{scheme}://{host}:{match['port']}{match['path'] or ''}".rstrip("/")


def _to_service(url: str) -> str | None:
    """The contact-book form of a legacy URL ('http://192.168.100.106:8080/v1' -> 'Nexus:8080/v1')."""
    parsed = urlparse(url)
    if not parsed.hostname or not parsed.port:
        return None
    if parsed.hostname in ("127.0.0.1", "localhost"):
        machine = "local"
    else:
        try:
            book = contacts.read()
        except OSError:
            return None
        machine = next((m["name"] for m in book["machines"] if m.get("ip") == parsed.hostname), None)
        machine = machine or next((p["name"].split()[0] for p in book["inhabitants"]
                                   if p.get("ip") == parsed.hostname and not p.get("machine")), None)
        if not machine:
            return None
    path = parsed.path.rstrip("/")
    for suffix in ("/api/v1/chunk",):
        if path.endswith(suffix):
            path = path[: -len(suffix)]
    return f"{machine}:{parsed.port}{path}"


def current_name() -> str:
    """The active Noob's name from noob.json (or a neutral fallback)."""
    return Noob.load().name


def main() -> int:
    import argparse
    ap = argparse.ArgumentParser(prog="noob", description="Show what a Noob's one config resolves to.")
    ap.add_argument("--config", default=None)
    ap.add_argument("--autonomy", action="store_true", help="print the autonomyd config it produces")
    ap.add_argument("--write-v2", metavar="PATH", help="write this Noob as noob.json v2 (backs up an existing file)")
    args = ap.parse_args()
    noob = Noob.load(args.config)
    if args.write_v2:
        target = Path(args.write_v2)
        if target.is_file():
            backup = target.with_name(target.name + ".v1")
            if not backup.exists():
                backup.write_bytes(target.read_bytes())
        tmp = target.with_name(target.name + ".tmp")
        tmp.write_text(json.dumps(noob.to_v2(), indent=2) + "\n", encoding="utf-8")
        os.chmod(tmp, 0o644)
        os.replace(tmp, target)
        print(f"wrote {target} (version 2, from {noob.source})")
        return 0
    print(json.dumps(noob.autonomy_config() if args.autonomy else noob.describe(), indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
