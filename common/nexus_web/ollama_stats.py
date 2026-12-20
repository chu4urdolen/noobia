"""Realtime Ollama and GPU statistics for the Nexus web service's Ollama view.

One background sampler (every 2 s) collects everything, so any number of
browsers can poll the cached snapshot without touching Ollama or the GPU:

- Ollama: up, version, loaded models (VRAM, context, unload time), installed
  model count (`/api/version`, `/api/ps`, `/api/tags`).
- Ollama's line: who is being answered and who waits, per agent, from
  common/dushich/status.py (Ollama's own sockets, the same for every agent).
- GPU: load, VRAM, power and its cap, temperature, fan, SM clock (nvidia-smi).
- Recent requests: generation calls Ollama finished in the last 10 minutes,
  from its journal ([GIN] lines): count, per endpoint, mean and max duration.
- History: the last 10 minutes of GPU load, power, VRAM, temperature, and
  queue length, for the sparklines.

Read-only: nothing here writes to Ollama, the GPU, or the journal.
"""

from __future__ import annotations

from collections import deque
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import threading
import time
import urllib.request

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path.insert(0, str(NOOBIA / "common/dushich"))
import status as dushich_status  # noqa: E402

OLLAMA = "http://127.0.0.1:11434"
INTERVAL_S = 2.0
HISTORY_POINTS = 300                 # 10 minutes at 2 s
HISTORY_FILE = Path(os.environ.get(
    "NOOBIA_GPU_HISTORY_FILE",
    str(Path.home() / ".local" / "state" / "noobia" / "gpu_history.json"),
))
HISTORY_SAVE_EVERY_S = 10.0
HISTORY_MAX_AGE_S = 900.0            # drop points older than 15 min on load
RECENT_WINDOW_MIN = 10
JOURNAL_EVERY_S = 10.0
GENERATION_ENDPOINTS = ("/api/chat", "/api/generate", "/api/embed", "/api/embeddings",
                        "/v1/responses", "/v1/chat/completions", "/v1/completions", "/v1/embeddings")
GPU_FIELDS = ("utilization.gpu", "memory.used", "memory.total", "power.draw", "power.limit",
              "temperature.gpu", "fan.speed", "clocks.sm", "name")
_GIN = re.compile(r'\[GIN\] (\S+) - (\S+) \| (\d+) \|\s*(\S+) \|\s*\S+ \| (\w+)\s+"([^"]+)"')
_DURATION = re.compile(r"(\d+(?:\.\d+)?)(h|ms|µs|us|ns|m|s)")
_UNIT_S = {"h": 3600.0, "m": 60.0, "s": 1.0, "ms": 1e-3, "µs": 1e-6, "us": 1e-6, "ns": 1e-9}


# -- parsers (pure) -------------------------------------------------------------------
def go_duration(text: str) -> float | None:
    """Seconds from a Go duration such as '1m0s', '13.89s', '40.85ms', '33.4µs'."""
    parts = _DURATION.findall(text)
    if not parts or "".join(n + u for n, u in parts) != text:
        return None
    return sum(float(n) * _UNIT_S[u] for n, u in parts)


def parse_gin(lines) -> list[dict]:
    """Finished generation requests from Ollama's [GIN] log lines."""
    found = []
    for line in lines:
        match = _GIN.search(line)
        if not match:
            continue
        day, clock, code, duration, method, path = match.groups()
        path = path.split("?")[0]
        seconds = go_duration(duration)
        if path not in GENERATION_ENDPOINTS or seconds is None:
            continue
        found.append({"time": f"{day.replace('/', '-')} {clock}", "status": int(code),
                      "method": method, "endpoint": path, "seconds": round(seconds, 3)})
    return found


def summarize_requests(requests: list[dict]) -> dict:
    durations = [r["seconds"] for r in requests]
    by_endpoint: dict[str, int] = {}
    for r in requests:
        by_endpoint[r["endpoint"]] = by_endpoint.get(r["endpoint"], 0) + 1
    return {"window_min": RECENT_WINDOW_MIN, "count": len(requests),
            "errors": sum(1 for r in requests if r["status"] >= 400),
            "by_endpoint": dict(sorted(by_endpoint.items(), key=lambda kv: -kv[1])),
            "mean_s": round(sum(durations) / len(durations), 1) if durations else None,
            "max_s": round(max(durations), 1) if durations else None,
            "last": requests[-8:][::-1]}


def parse_gpu(csv_line: str) -> dict | None:
    """One `nvidia-smi --query-gpu=... --format=csv,noheader,nounits` line."""
    values = [v.strip() for v in csv_line.split(",")]
    if len(values) != len(GPU_FIELDS):
        return None

    def number(value: str) -> float | None:
        try:
            return float(value)
        except ValueError:
            return None  # "[N/A]" and friends
    util, used, total, power, limit, temp, fan, clock = (number(v) for v in values[:8])
    return {"name": values[8], "util_pct": util, "mem_used_mib": used, "mem_total_mib": total,
            "power_w": power, "power_limit_w": limit, "temp_c": temp, "fan_pct": fan,
            "sm_clock_mhz": clock}


# -- readers (side effects bounded by timeouts) ------------------------------------------
def _get_json(path: str, timeout: float = 1.0) -> dict | None:
    try:
        with urllib.request.urlopen(OLLAMA + path, timeout=timeout) as reply:
            return json.loads(reply.read().decode("utf-8"))
    except (OSError, ValueError):
        return None


def read_ollama() -> dict:
    version = _get_json("/api/version")
    if version is None:
        return {"up": False, "version": None, "loaded": [], "installed": None}
    ps = _get_json("/api/ps") or {}
    tags = _get_json("/api/tags", timeout=2.0) or {}
    loaded = [{"name": m.get("name") or m.get("model"),
               "size_vram_gib": round((m.get("size_vram") or 0) / 2**30, 1),
               "size_gib": round((m.get("size") or 0) / 2**30, 1),
               "context": m.get("context_length"),
               "params": (m.get("details") or {}).get("parameter_size"),
               "quant": (m.get("details") or {}).get("quantization_level"),
               "expires_at": m.get("expires_at")} for m in ps.get("models") or []]
    return {"up": True, "version": version.get("version"), "loaded": loaded,
            "installed": len(tags.get("models") or [])}


def read_gpu() -> dict | None:
    try:
        out = subprocess.run(["nvidia-smi", f"--query-gpu={','.join(GPU_FIELDS)}",
                              "--format=csv,noheader,nounits"],
                             capture_output=True, text=True, timeout=3, check=True).stdout
    except (OSError, subprocess.SubprocessError):
        return None
    return parse_gpu(out.splitlines()[0]) if out.strip() else None


def read_recent() -> dict:
    try:
        out = subprocess.run(["journalctl", "-u", "ollama", "--no-pager", "-o", "cat",
                              "--since", f"-{RECENT_WINDOW_MIN}min"],
                             capture_output=True, text=True, timeout=5, check=False).stdout
    except (OSError, subprocess.SubprocessError):
        return summarize_requests([])
    return summarize_requests(parse_gin(out.splitlines()))


def read_line() -> tuple[list[dict], dict]:
    """(Ollama's line, per-agent states) from dushich-status."""
    procs = dushich_status.read_processes()
    ollama = dushich_status.ollama_state(ttl=0)
    line = dushich_status.requests_now(procs) if ollama["up"] else []
    live = dushich_status.jobs(procs)
    agents = {a: dushich_status.agent_state(a, line, live, ollama, dushich_status.blocked_handoff(a))
              for a in dushich_status.AGENTS}
    return line, agents


# -- sampler ---------------------------------------------------------------------------------
class Sampler:
    """Collects a snapshot every INTERVAL_S seconds in a daemon thread."""

    def __init__(self, interval: float = INTERVAL_S, history_file: Path | None = HISTORY_FILE):
        self.interval = interval
        self.history_file = Path(history_file) if history_file else None
        self.lock = threading.Lock()
        self.history = {k: deque(maxlen=HISTORY_POINTS)
                        for k in ("t", "util", "power", "mem", "temp", "queue")}
        self.snapshot: dict = {"ready": False}
        self._recent = summarize_requests([])
        self._recent_at = 0.0
        self._saved_at = 0.0
        self._stop = threading.Event()
        self._load_history()
        self.thread = threading.Thread(target=self._run, name="ollama-sampler", daemon=True)

    def _load_history(self) -> None:
        if not self.history_file:
            return
        try:
            raw = json.loads(self.history_file.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            return
        if not isinstance(raw, dict) or not isinstance(raw.get("t"), list):
            return
        cutoff = time.time() - HISTORY_MAX_AGE_S
        keys = tuple(self.history.keys())
        n = min(len(raw.get(k, [])) for k in keys if isinstance(raw.get(k), list))
        if n <= 0:
            return
        for i in range(max(0, n - HISTORY_POINTS), n):
            t_val = raw["t"][i]
            if not isinstance(t_val, (int, float)) or t_val < cutoff:
                continue
            for k in keys:
                self.history[k].append(raw[k][i])

    def _save_history(self, data: dict) -> None:
        if not self.history_file:
            return
        try:
            self.history_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.history_file.with_suffix(".tmp")
            tmp.write_text(json.dumps(data, ensure_ascii=True), encoding="utf-8")
            os.replace(tmp, self.history_file)
        except OSError:
            pass

    def start(self) -> "Sampler":
        self.thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()

    def sample(self) -> dict:
        now = time.time()
        ollama = read_ollama()
        gpu = read_gpu()
        try:
            line, agents = read_line()
        except (OSError, subprocess.SubprocessError):
            line, agents = [], {}
        if now - self._recent_at >= JOURNAL_EVERY_S:
            self._recent, self._recent_at = read_recent(), now
        with self.lock:
            h = self.history
            h["t"].append(round(now))
            h["util"].append(gpu and gpu["util_pct"])
            h["power"].append(gpu and gpu["power_w"])
            h["mem"].append(gpu and gpu["mem_used_mib"] and round(gpu["mem_used_mib"] / 1024, 2))
            h["temp"].append(gpu and gpu["temp_c"])
            h["queue"].append(len(line))
            self.snapshot = {
                "ready": True, "time": now, "interval_s": self.interval,
                "ollama": ollama, "gpu": gpu,
                "line": [{"place": i + 1, "agent": r.get("agent") or "?", "kind": r.get("kind"),
                          "label": dushich_status.LABELS.get(r.get("kind"), r.get("kind")),
                          "state": r["state"], "waited_s": round(r["waited_ms"] / 1000)}
                         for i, r in enumerate(line)],
                "agents": {a: {"text": s["text"], "level": s["level"], "state": s["state"]}
                           for a, s in agents.items()},
                "recent": self._recent,
                "history": {k: list(v) for k, v in h.items()},
            }
            should_save = (now - self._saved_at) >= HISTORY_SAVE_EVERY_S
            hist_copy = self.snapshot["history"] if should_save else None
            if should_save:
                self._saved_at = now
        if hist_copy is not None:
            self._save_history(hist_copy)
        return self.snapshot

    def current(self) -> dict:
        with self.lock:
            return self.snapshot

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                self.sample()
            except Exception as exc:  # noqa: BLE001 - the sampler must keep running
                with self.lock:
                    self.snapshot = {**self.snapshot, "error": f"{type(exc).__name__}: {exc}"}
            self._stop.wait(self.interval)
