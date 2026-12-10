"""UPS telemetry sampler for Nexus (:112 hub and Argus's /wall screen).

Reads live values from Network UPS Tools (`upsc nexus-ups@localhost`) on a
5-second cadence, keeps a 10-minute scrolling history (120 points), and logs
notable power events (on-battery transitions, brownout sags, surges, or USB
disconnects). Read-only and bounded: if NUT or the UPS is unavailable, the
snapshot reports `available: False` without disrupting the rest of nexus-web.
"""

from __future__ import annotations

from collections import deque
import subprocess
import threading
import time

HISTORY_POINTS = 120
EVENT_LIMIT = 20
DEFAULT_TARGET = "nexus-ups@localhost"
SAG_THRESHOLD_V = 205.0
SURGE_THRESHOLD_V = 248.0


def _to_float(raw: str | None) -> float | None:
    if raw is None:
        return None
    s = raw.strip()
    if not s:
        return None
    try:
        return float(s)
    except ValueError:
        return None


def parse_upsc(text: str) -> dict:
    """Parse `upsc` key: value output into a clean telemetry dict."""
    raw: dict[str, str] = {}
    for line in text.splitlines():
        if ":" not in line:
            continue
        k, _, v = line.partition(":")
        raw[k.strip()] = v.strip()

    status = raw.get("ups.status", "").strip()
    tokens = set(status.split()) if status else set()
    in_v = _to_float(raw.get("input.voltage"))
    out_v = _to_float(raw.get("output.voltage"))
    freq = _to_float(raw.get("input.frequency"))
    load_pct = _to_float(raw.get("ups.load"))
    bat_pct = _to_float(raw.get("battery.charge"))
    bat_v = _to_float(raw.get("battery.voltage"))
    temp_c = _to_float(raw.get("ups.temperature"))
    va_nom = _to_float(raw.get("ups.power.nominal"))
    w_nom = _to_float(raw.get("ups.realpower.nominal"))
    est_watts = round(load_pct * w_nom / 100.0) if (load_pct is not None and w_nom is not None) else None

    return {
        "status": status or "UNKNOWN",
        "online": "OL" in tokens,
        "on_battery": "OB" in tokens,
        "low_battery": "LB" in tokens,
        "input_v": in_v,
        "output_v": out_v,
        "input_freq": freq,
        "load_pct": load_pct,
        "bat_pct": bat_pct,
        "bat_v": bat_v,
        "temp_c": temp_c,
        "power_nominal_va": int(va_nom) if va_nom is not None else None,
        "realpower_nominal_w": int(w_nom) if w_nom is not None else None,
        "est_watts": est_watts,
        "mfr": raw.get("ups.mfr") or raw.get("device.mfr") or "",
        "model": raw.get("ups.model") or raw.get("device.model") or "",
        "firmware": raw.get("ups.firmware") or "",
        "ups_type": raw.get("ups.type") or "",
        "beeper": raw.get("ups.beeper.status") or "",
    }


def query_upsc(target: str = DEFAULT_TARGET, timeout: float = 4.0) -> dict:
    run = subprocess.run(["upsc", target], capture_output=True, text=True, timeout=timeout)
    if run.returncode != 0:
        err = (run.stderr or run.stdout or f"upsc exit {run.returncode}").strip()
        raise RuntimeError(err.splitlines()[-1] if err else f"upsc exit {run.returncode}")
    return parse_upsc(run.stdout)


class UpsSampler:
    def __init__(self, target: str = DEFAULT_TARGET, interval: float = 5.0, reader=None):
        self.target = target
        self.interval = interval
        self.reader = reader or (lambda: query_upsc(self.target))
        self.lock = threading.Lock()
        self.history = {k: deque(maxlen=HISTORY_POINTS)
                        for k in ("t", "in_v", "out_v", "load", "bat_pct", "bat_v", "freq", "temp")}
        self.events: deque[dict] = deque(maxlen=EVENT_LIMIT)
        self.snapshot: dict = {"ready": False, "available": False}
        self._last_status: str | None = None
        self._last_mains_alert: str | None = None
        self._was_available: bool | None = None
        self._stop = threading.Event()
        self.thread = threading.Thread(target=self._run, name="ups-sampler", daemon=True)

    def start(self) -> "UpsSampler":
        self.thread.start()
        return self

    def stop(self) -> None:
        self._stop.set()

    def _note_event(self, now: float, kind: str, message: str) -> None:
        self.events.append({"time": round(now), "kind": kind, "message": message})

    def sample(self) -> dict:
        now = time.time()
        try:
            data = self.reader()
        except Exception as exc:  # noqa: BLE001
            err = f"{type(exc).__name__}: {exc}"[:200]
            with self.lock:
                if self._was_available is True:
                    self._note_event(now, "error", f"UPS telemetry lost ({err})")
                self._was_available = False
                self.snapshot = {
                    "ready": True,
                    "available": False,
                    "time": now,
                    "interval_s": self.interval,
                    "target": self.target,
                    "error": err,
                    "history": {k: list(v) for k, v in self.history.items()},
                    "events": list(self.events),
                }
            return self.snapshot

        with self.lock:
            if self._was_available is False:
                self._note_event(now, "ok", "UPS telemetry restored")
            self._was_available = True

            status = data["status"]
            if self._last_status is not None and status != self._last_status:
                kind = "critical" if data["low_battery"] else "warning" if data["on_battery"] else "ok"
                self._note_event(now, kind, f"status {self._last_status} -> {status}")
            self._last_status = status

            in_v = data["input_v"]
            mains_alert = None
            if in_v is not None and data["online"]:
                if in_v < SAG_THRESHOLD_V:
                    mains_alert = "sag"
                elif in_v > SURGE_THRESHOLD_V:
                    mains_alert = "surge"
            if mains_alert and mains_alert != self._last_mains_alert:
                label = "mains sag" if mains_alert == "sag" else "mains surge"
                self._note_event(now, "warning", f"{label}: {in_v:.1f} V (out {data['output_v']} V)")
            self._last_mains_alert = mains_alert

            h = self.history
            h["t"].append(round(now))
            h["in_v"].append(in_v)
            h["out_v"].append(data["output_v"])
            h["load"].append(data["load_pct"])
            h["bat_pct"].append(data["bat_pct"])
            h["bat_v"].append(data["bat_v"])
            h["freq"].append(data["input_freq"])
            h["temp"].append(data["temp_c"])

            self.snapshot = {
                "ready": True,
                "available": True,
                "time": now,
                "interval_s": self.interval,
                "target": self.target,
                "ups": data,
                "history": {k: list(v) for k, v in h.items()},
                "events": list(self.events),
            }
            return self.snapshot

    def current(self) -> dict:
        with self.lock:
            return self.snapshot

    def _run(self) -> None:
        while not self._stop.is_set():
            self.sample()
            self._stop.wait(self.interval)
