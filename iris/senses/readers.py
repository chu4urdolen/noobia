"""Iris-1 hardware readers built on common/autonomy/sensekit (Council #3, T1).

All readers live in iris/ (device-specific hardware per PLACEMENT.md rule 1) and run on
top of the shared sensekit framework (common/autonomy/sensekit/).

Transport boundary (T0 dc3a1343):
  - Readers talk ONLY to Neo's local AF_UNIX NRP broker socket
    (default /var/lib/noobia/iris/nrp.sock, overridable via IRIS_NRP_SOCKET).
  - Never connect directly to Iris's single-client USB endpoint 192.168.77.1:4242.
  - Strictly read-only hardware queries: no ESP flash, no reboot, no raw media payloads
    (camera JPEGs and mic WAVs stay referenced by artifact ID only).
"""

from __future__ import annotations

import itertools
import os
from pathlib import Path
import re
import socket
import statistics
import sys
import threading
import time
from typing import Any, Callable, Dict, Iterable, List, Optional, Tuple
import uuid

NOOBIA = Path(__file__).resolve().parents[2]
if str(NOOBIA) not in sys.path:
    sys.path.insert(0, str(NOOBIA))

from common.autonomy.sensekit.kit import Event, Sense, band  # noqa: E402
from common.autonomy.sensekit.loop import SenseScheduler  # noqa: E402

DEFAULT_BROKER_SOCKET = "/var/lib/noobia/iris/nrp.sock"
MAX_LINE_BYTES = 4096

_KV_RE = re.compile(r"([A-Za-z_][A-Za-z0-9_]*)=([^\s]+)")
_TEXT_TAIL_RE = re.compile(r"(?:^|\s)text=(.*)$")
_NUM_RE = re.compile(r"^-?\d+(?:\.\d+)?$")


def broker_socket_path() -> str:
    return os.environ.get("IRIS_NRP_SOCKET", DEFAULT_BROKER_SOCKET)


def parse_kv(text: str) -> Dict[str, Any]:
    """Parse space-separated key=value tokens from an NRP/1 reply or event body.

    Per firmware 0.8.0 (#1423), ``text=`` is always the final field and runs to the
    end of the line so multi-word messages (NOTIFY/PHRASE) are preserved verbatim.
    """
    raw = text or ""
    tail_text: Optional[str] = None
    m = _TEXT_TAIL_RE.search(raw)
    if m:
        tail_text = m.group(1).strip()
        raw = raw[: m.start()]
    out: Dict[str, Any] = {}
    for k, v in _KV_RE.findall(raw):
        if _NUM_RE.fullmatch(v):
            out[k] = float(v) if "." in v else int(v)
        else:
            out[k] = v
    if tail_text is not None:
        out["text"] = tail_text
    return out


class NrpBrokerClient:
    """Bounded client for Neo's local AF_UNIX NRP/1 broker."""

    def __init__(self, socket_path: Optional[str] = None, timeout: float = 3.0):
        self.socket_path = socket_path or broker_socket_path()
        self.timeout = float(timeout)
        self._ids = itertools.count(1)

    def call(self, command: str, timeout: Optional[float] = None) -> Tuple[bool, str]:
        """Send one bounded NRP/1 frame (`NRP/1 <id> <command>`) and parse `NRP/1 <id> OK|ERR ...`."""
        cmd = (command or "").strip()
        if not cmd or "\n" in cmd or "\r" in cmd:
            raise ValueError("NRP command must be a single non-empty line")
        req_id = next(self._ids)
        frame = f"NRP/1 {req_id} {cmd}\n".encode("utf-8")
        t = self.timeout if timeout is None else float(timeout)
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(t)
            sock.connect(self.socket_path)
            sock.sendall(frame)
            with sock.makefile("rb") as stream:
                raw = stream.readline(MAX_LINE_BYTES + 2)
        if not raw:
            raise ConnectionError("broker closed connection without reply")
        line = raw.decode("utf-8", "replace").strip()
        parts = line.split(" ", 3)
        if len(parts) < 3 or parts[0] != "NRP/1" or parts[1] != str(req_id):
            return False, line
        status = parts[2].upper()
        body = parts[3] if len(parts) == 4 else ""
        return status == "OK", body

    def subscribe(
        self,
        on_line: Callable[[str], None],
        stop_event: Optional[threading.Event] = None,
        durable: bool = False,
        read_timeout: float = 1.0,
    ) -> None:
        """Subscribe to raw NRP/1 `0 EVENT ...` lines from the broker until stop_event or EOF."""
        sub_cmd = b"SUBSCRIBE DURABLE\n" if durable else b"SUBSCRIBE\n"
        with socket.socket(socket.AF_UNIX, socket.SOCK_STREAM) as sock:
            sock.settimeout(self.timeout)
            sock.connect(self.socket_path)
            sock.sendall(sub_cmd)
            sock.settimeout(read_timeout)
            buf = b""
            while not (stop_event and stop_event.is_set()):
                try:
                    chunk = sock.recv(4096)
                except socket.timeout:
                    continue
                if not chunk:
                    break
                buf += chunk
                while b"\n" in buf:
                    raw_line, buf = buf.split(b"\n", 1)
                    if len(raw_line) > MAX_LINE_BYTES:
                        on_line("NRP/1 0 EVENT BROKER_OVERSIZE reason=line_exceeds_limit")
                        continue
                    text = raw_line.decode("utf-8", "replace").strip()
                    if text:
                        on_line(text)


# -- Iris-specific Sensekit readers ------------------------------------------------------------

LIGHT_LEVELS: List[Tuple[str, Optional[float]]] = [
    ("dark", 400.0),
    ("dim", 1200.0),
    ("indoor", 2800.0),
    ("bright", None),
]

DISTANCE_LEVELS: List[Tuple[str, Optional[float]]] = [
    ("near", 40.0),
    ("mid", 150.0),
    ("far", None),
]

SOUND_LEVELS: List[Tuple[str, Optional[float]]] = [
    ("quiet", 150.0),
    ("ambient", 600.0),
    ("active", 1800.0),
    ("loud", None),
]


class IrisEnvironmentSense(Sense):
    """Photoresistor (GPIO1), DHT11 (GPIO15), and ultrasonic (GPIO16/48) via broker."""

    name = "iris_env"

    def __init__(self, client: Optional[NrpBrokerClient] = None):
        self.client = client or NrpBrokerClient()

    def observe(self) -> Dict[str, Any]:
        obs: Dict[str, Any] = {}
        ok, body = self.client.call("CALL LIGHT_READ")
        if ok:
            kv = parse_kv(body)
            val = kv.get("raw", kv.get("adc", kv.get("light")))
            if isinstance(val, (int, float)):
                obs["light"] = float(val)
        ok, body = self.client.call("CALL TEMP_HUMIDITY_READ 0")
        if ok:
            kv = parse_kv(body)
            # NRP replies put the first measurement inside detail=, for example
            # value=231 detail=temperature_c=23.1 humidity_pct=37.6.
            kv.update(parse_kv(str(kv.get("detail", ""))))
            if isinstance(kv.get("temperature_c"), (int, float)):
                obs["temp_c"] = float(kv["temperature_c"])
            if isinstance(kv.get("humidity_pct"), (int, float)):
                obs["humidity"] = float(kv["humidity_pct"])
        ok, body = self.client.call("CALL ULTRASONIC_READ 3 30000")
        if ok:
            kv = parse_kv(body)
            kv.update(parse_kv(str(kv.get("detail", ""))))
            dist_mm = kv.get("distance_mm", kv.get("value"))
            if isinstance(dist_mm, (int, float)) and dist_mm >= 0:
                obs["distance_cm"] = float(dist_mm) / 10.0
        return obs

    def detect(
        self, prev: Dict[str, Any], obs: Dict[str, Any], now: float
    ) -> Tuple[List[Event], Dict[str, Any]]:
        events: List[Event] = []
        state = dict(prev)

        if "light" in obs:
            new_band = band(obs["light"], LIGHT_LEVELS, prev.get("light_band"), hysteresis=120.0)
            if prev.get("light_band") and new_band != prev.get("light_band"):
                events.append(Event(
                    event="light_change",
                    fields={"from": prev["light_band"], "to": new_band, "raw": int(obs["light"])},
                    text=f"Light shifted from {prev['light_band']} to {new_band}",
                    cooldown_s=60.0,
                    priority=15,
                ))
            state["light_band"] = new_band
            state["light_raw"] = obs["light"]
            state["light_at"] = now

        if "distance_cm" in obs:
            window = [float(x) for x in prev.get("distance_window", [])[-4:]]
            window.append(float(obs["distance_cm"]))
            state["distance_window"] = window
            state["distance_at"] = now
            filtered_cm = float(statistics.median(window))
            prev_band = prev.get("distance_band")
            cand_band = band(filtered_cm, DISTANCE_LEVELS, prev_band, hysteresis=8.0)
            if not prev_band:
                state["distance_band"] = cand_band
                state.pop("distance_pending_band", None)
                state["distance_pending_count"] = 0
            elif cand_band == prev_band:
                state["distance_band"] = prev_band
                state.pop("distance_pending_band", None)
                state["distance_pending_count"] = 0
            else:
                if prev.get("distance_pending_band") == cand_band:
                    count = int(prev.get("distance_pending_count", 0)) + 1
                else:
                    count = 1
                if count >= 2:
                    events.append(Event(
                        event="proximity_change",
                        fields={"from": prev_band, "to": cand_band, "cm": round(filtered_cm, 1)},
                        text=f"Ultrasonic range moved from {prev_band} to {cand_band} ({filtered_cm:.1f} cm)",
                        cooldown_s=60.0,
                        priority=25 if cand_band == "near" else 15,
                    ))
                    state["distance_band"] = cand_band
                    state.pop("distance_pending_band", None)
                    state["distance_pending_count"] = 0
                else:
                    state["distance_band"] = prev_band
                    state["distance_pending_band"] = cand_band
                    state["distance_pending_count"] = count

        if "temp_c" in obs:
            state["temp_current_c"] = obs["temp_c"]
            state["temp_at"] = now
            last_t = prev.get("temp_c")
            if last_t is not None and abs(obs["temp_c"] - float(last_t)) >= 1.5:
                events.append(Event(
                    event="temp_shift",
                    fields={"from_c": round(float(last_t), 1), "to_c": round(obs["temp_c"], 1)},
                    text=f"Temperature shifted from {float(last_t):.1f}C to {obs['temp_c']:.1f}C",
                    cooldown_s=120.0,
                    priority=15,
                ))
                state["temp_c"] = obs["temp_c"]
            elif last_t is None:
                state["temp_c"] = obs["temp_c"]

        if "humidity" in obs:
            state["humidity_current"] = obs["humidity"]
            state["humidity_at"] = now
            last_h = prev.get("humidity")
            if last_h is not None and abs(obs["humidity"] - float(last_h)) >= 8.0:
                events.append(Event(
                    event="humidity_shift",
                    fields={"from_pct": round(float(last_h), 1), "to_pct": round(obs["humidity"], 1)},
                    text=f"Humidity shifted from {float(last_h):.0f}% to {obs['humidity']:.0f}%",
                    cooldown_s=120.0,
                    priority=10,
                ))
                state["humidity"] = obs["humidity"]
            elif last_h is None:
                state["humidity"] = obs["humidity"]

        return events, state


class IrisSoundSense(Sense):
    """Read-only I2S microphone level (MSM261D3526H1CPM, GPIO35/36/37) via broker."""

    name = "iris_sound"
    # Her own voice is not the room (Tom, 2026-12-13: 'why does she say the same thing multiple
    # times?'): while her speaker plays (it holds this lock) and a few seconds after, the level is
    # not read, so her own words cannot wake her to talk about the noise they made.
    SAY_LOCK = Path(os.environ.get("IRIS_SAY_LOCK", "/var/lib/noobia/iris/say.lock"))
    QUIET_AFTER_S = 5.0

    def __init__(self, client: Optional[NrpBrokerClient] = None, clock: Callable[[], float] = time.monotonic):
        self.client = client or NrpBrokerClient()
        self.clock = clock
        self._spoke_at = float("-inf")

    def speaking(self) -> bool:
        import fcntl
        now = self.clock()
        try:
            with open(self.SAY_LOCK, "a") as fh:
                try:
                    fcntl.flock(fh, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    fcntl.flock(fh, fcntl.LOCK_UN)
                except OSError:
                    self._spoke_at = now
                    return True
        except OSError:
            pass                                   # no speaker lock: nothing to wait for
        return now - self._spoke_at < self.QUIET_AFTER_S

    def observe(self) -> Dict[str, Any]:
        if self.speaking():
            return {"ok": False, "detail": "her own speaker is playing"}
        ok, body = self.client.call("CALL MIC_LEVEL")
        if not ok:
            return {"ok": False, "detail": body}
        kv = parse_kv(body)
        # Firmware 0.8 answers "value=47 detail=rms=47": the level is in value=.
        rms = next((kv[k] for k in ("rms", "level", "value", "peak")
                    if isinstance(kv.get(k), (int, float))), None)
        obs: Dict[str, Any] = {"ok": True}
        if isinstance(rms, (int, float)):
            obs["rms"] = float(rms)
        if isinstance(kv.get("peak"), (int, float)):
            obs["peak"] = float(kv["peak"])
        return obs

    def detect(
        self, prev: Dict[str, Any], obs: Dict[str, Any], now: float
    ) -> Tuple[List[Event], Dict[str, Any]]:
        if not obs.get("ok") or "rms" not in obs:
            return [], dict(prev)
        events: List[Event] = []
        state = dict(prev)
        new_band = band(obs["rms"], SOUND_LEVELS, prev.get("sound_band"), hysteresis=60.0)
        if prev.get("sound_band") and new_band != prev.get("sound_band"):
            events.append(Event(
                event="sound_level_change",
                fields={"from": prev["sound_band"], "to": new_band, "rms": int(obs["rms"])},
                text=f"Room sound changed from {prev['sound_band']} to {new_band}",
                cooldown_s=15.0,
                priority=25 if new_band == "loud" else 15,
            ))
        state["sound_band"] = new_band
        state["rms"] = obs["rms"]
        state["rms_at"] = now
        return events, state


class IrisLinkHealthSense(Sense):
    """Observe broker/ESP link health and gap counters (read-only; never reboots)."""

    name = "iris_link"

    def __init__(self, client: Optional[NrpBrokerClient] = None):
        self.client = client or NrpBrokerClient()

    def observe(self) -> Dict[str, Any]:
        try:
            ping_ok, ping_body = self.client.call("PING")
            st_ok, st_body = self.client.call("BROKER_STATUS")
            kv = parse_kv(st_body) if st_ok else parse_kv(ping_body) if ping_ok else {}
            dropped = int(kv.get("dropped", 0)) if isinstance(kv.get("dropped"), (int, float)) else 0
            oversize = int(kv.get("oversize", 0)) if isinstance(kv.get("oversize"), (int, float)) else 0
            return {
                "reachable": bool(ping_ok),
                "reconnects": int(kv.get("reconnects", 0)) if isinstance(kv.get("reconnects"), (int, float)) else 0,
                "dropped": dropped + oversize,
                "detail": ping_body or st_body,
            }
        except OSError as exc:
            return {"reachable": False, "reconnects": 0, "dropped": 0, "detail": str(exc)}

    def detect(
        self, prev: Dict[str, Any], obs: Dict[str, Any], now: float
    ) -> Tuple[List[Event], Dict[str, Any]]:
        events: List[Event] = []
        state = dict(prev)
        was = prev.get("reachable")
        cur = bool(obs.get("reachable"))
        if was is not None and cur != was:
            events.append(Event(
                event="esp_link_up" if cur else "esp_link_down",
                fields={"reachable": int(cur)},
                text="ESP USB link recovered via broker" if cur else f"ESP USB link lost: {obs.get('detail', '')}",
                cooldown_s=5.0,
                priority=40 if not cur else 15,
            ))
        prev_drop = int(prev.get("dropped", 0))
        cur_drop = int(obs.get("dropped", 0))
        if cur and cur_drop > prev_drop:
            events.append(Event(
                event="broker_gap",
                fields={"dropped_delta": cur_drop - prev_drop, "dropped_total": cur_drop},
                text=f"Broker reported {cur_drop - prev_drop} dropped events",
                cooldown_s=15.0,
                priority=35,
            ))
        state["reachable"] = cur
        if cur:
            state["dropped"] = cur_drop
            state["reconnects"] = int(obs.get("reconnects", 0))
        return events, state


# -- Async NRP/1 event stream translation (broker SUBSCRIBE -> sensekit Events) ----------------

def parse_nrp_event_line(raw_line: str, receive_ts: Optional[float] = None) -> Optional[Event]:
    """Translate one broker SUBSCRIBE line into a sensekit Event.

    Handles both:
      - `BROKER/1 LINK_UP ...` / `BROKER/1 LINK_DOWN ...` (ignores `BROKER/1 READY`)
      - real ESP/broker frames: `NRP/1 0 EVENT <KIND> ...`

    Preserves source, receive time, stable event ID, and any gap/overflow marker.
    Media captures remain artifact references (never raw image/audio bytes).
    """
    line = (raw_line or "").strip()
    if not line:
        return None
    parts = line.split(" ", 4)
    if parts[0].upper() == "BROKER/1":
        if len(parts) < 2:
            return None
        kind = parts[1].upper()
        if kind == "READY":
            return None
        rest = " ".join(parts[2:]) if len(parts) > 2 else ""
        source = "iris_broker"
    elif len(parts) >= 4 and parts[0] == "NRP/1" and parts[1] == "0" and parts[2].upper() == "EVENT":
        kind = parts[3].upper()
        rest = parts[4] if len(parts) == 5 else ""
        source = "iris_broker" if kind.startswith("BROKER_") or kind in ("LINK_DOWN", "LINK_UP") else "iris_esp"
    else:
        return None
    kv = parse_kv(rest)
    recv = round(float(receive_ts if receive_ts is not None else time.time()), 3)
    ev_id = str(kv.get("id") or f"iris-{uuid.uuid4().hex}")
    event_name = re.sub(r"[^a-z0-9_]", "_", kind.lower())[:48] or "esp_event"

    fields: Dict[str, Any] = {
        "id": ev_id,
        "source": source,
        "recv_ts": recv,
    }
    if "ts" in kv:
        fields["capture_ts"] = kv["ts"]
    for safe_key in ("artifact", "path", "count", "reason", "dropped", "channel", "code", "level",
                     "priority", "duty", "slot"):
        if safe_key in kv:
            fields[safe_key] = kv[safe_key]

    priority = {
        "LINK_DOWN": 40,
        "BROKER_GAP": 35,
        "BROKER_OVERSIZE": 35,
        "MOTION": 25,
        "IR_RX": 20,
        "SOUND": 20,
        "NOTIFY": 25,
        "PHRASE": 15,
        "CAMERA_CAPTURED": 15,
        "LINK_UP": 10,
    }.get(kind, 20)

    ev_text = str(kv["text"])[:240] if "text" in kv else f"{kind} {rest}".strip()[:240]
    return Event(
        event=event_name,
        fields=fields,
        text=ev_text,
        cooldown_s=0.0,
        priority=priority,
    )


def build_iris_scheduler(
    client: Optional[NrpBrokerClient] = None,
    *,
    dry_run: bool = False,
    sense_mod: Any = None,
    state_dir: Optional[Path] = None,
) -> SenseScheduler:
    """Register Iris-1's read-only sensekit readers on a shared SenseScheduler."""
    cli = client or NrpBrokerClient()
    sched = SenseScheduler()
    senses: Iterable[Tuple[Sense, float]] = (
        (IrisEnvironmentSense(cli), 15.0),
        (IrisSoundSense(cli), 5.0),
        (IrisLinkHealthSense(cli), 10.0),
    )
    for sense, interval_s in senses:
        sf = str(state_dir / f"{sense.name}.json") if state_dir else None
        sched.register(
            sense.name,
            lambda s=sense, path=sf: s.run(dry_run=dry_run, state_file=path, sense_mod=sense_mod),
            interval_s=interval_s,
        )
    return sched
