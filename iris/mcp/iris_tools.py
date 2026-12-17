"""Iris's MCP tools: loaded from iris_tools.json by common/mcp/noob_mcp.py.

- existing: one NRP/1 call to the ESP32. Transport (IRIS_TRANSPORT):
  "broker" on Neo, where Iris's agent lives: Neo's local NRP broker socket,
  which owns the ESP32's USB link (the default when that socket exists);
  "ble" on Nexus: irisctl over BLE, the backup control path.
- planned: the function ID is reserved but not in the firmware yet; the tool
  answers that, and sends nothing, until a flash marks it existing.
- local: Iris's casebook, a SQLite file with her own memory (on Neo), and
  iris_look, her sight: a photo, read back through the broker, described by
  Nexus's vision; and iris_say, her voice: Nexus's voice service speaks her words
  and her NanoPi plays them on her speaker.
"""
from __future__ import annotations

import json
import os
import re
import sqlite3
import subprocess
import time
from pathlib import Path
from typing import Any, Callable, Dict, List, Tuple

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
CATALOG = Path(__file__).with_name("iris_tools.json")
IRISCTL = NOOBIA / "iris/tools/irisctl"
# Her casebook lives with her own memory on Neo (AUTONOMOUS_NOOBS section 7); on Nexus (tests,
# backup use) it falls back to her private folder there.
_NEO_MEMORY = Path("/var/lib/noobia/memory")
CASEBOOK = Path(os.environ.get("IRIS_CASEBOOK") or (str(_NEO_MEMORY / "casebook.sqlite3") if _NEO_MEMORY.is_dir()
                else str(NOOBIA / "iris/private/casebook.sqlite3")))


def _irisctl(argv: List[str], timeout: float = 60.0) -> str:
    res = subprocess.run(["/bin/bash", str(IRISCTL), *argv], capture_output=True, text=True,
                         timeout=timeout, stdin=subprocess.DEVNULL, check=False)
    out = (res.stdout or "").strip()
    if res.returncode != 0:
        raise RuntimeError(f"Iris did not answer: {(res.stderr or out).strip()[-300:]}")
    return out.splitlines()[-1] if out else ""


BROKER_SOCKET = os.environ.get("IRIS_NRP_SOCKET", "/var/lib/noobia/iris/nrp.sock")


def transport() -> str:
    chosen = os.environ.get("IRIS_TRANSPORT", "")
    if chosen in ("ble", "broker"):
        return chosen
    return "broker" if Path(BROKER_SOCKET).exists() else "ble"


def nrp_command(spec: Dict[str, Any], schema: Dict[str, Any], args: Dict[str, Any]) -> str:
    """The NRP/1 command text (CALL or CALL_MIXED), as irisctl builds it."""
    argv = nrp_argv(spec, schema, args)
    if argv[0] == "call-mixed":
        text = argv[-1].replace("\\", "\\\\").replace('"', '\\"')
        return " ".join(["CALL_MIXED", *argv[1:-1]]) + f' "{text}"'
    return " ".join(argv[2:])


def _nrp_client() -> str:
    """The broker client the Neo packet installs; the repo copy elsewhere (tests, Nexus)."""
    installed = os.environ.get("IRIS_NRP_CLIENT", "/var/lib/noobia/iris/nrp_client.py")
    return installed if Path(installed).is_file() else str(NOOBIA / "common/autonomy/nrp_client.py")


_CLIENT = None


def _client_module():
    """Load the installed nrp_client once, in-process: a new Python costs ~0.8 s on Neo."""
    global _CLIENT
    if _CLIENT is None:
        import importlib.util
        spec = importlib.util.spec_from_file_location("iris_nrp_client", _nrp_client())
        _CLIENT = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(_CLIENT)
    return _CLIENT


def _broker_call(command: str, timeout: float = 15.0) -> str:
    """One NRP/1 frame through Neo's local broker, using the installed client's connect()."""
    req = f"mcp{os.getpid()}x{int(time.time() * 1000) % 100000}"
    frame = f"NRP/1 {req} {command}"
    if "\n" in frame or len(frame) > 4096:
        raise ValueError("command does not fit one NRP/1 frame")
    prefix = f"NRP/1 {req} "
    with _client_module().connect(BROKER_SOCKET, timeout) as sock:
        sock.sendall((frame + "\n").encode())
        with sock.makefile("rb") as stream:
            for _ in range(200):  # skip events or other traffic until this request's reply
                line = stream.readline(8192)
                if not line:
                    break
                reply = line.decode("utf-8", "replace").rstrip("\r\n")
                if reply.startswith(prefix):
                    return reply[len(prefix):]
    raise RuntimeError("broker closed or never answered this request")


def nrp_argv(spec: Dict[str, Any], schema: Dict[str, Any], args: Dict[str, Any]) -> List[str]:
    """irisctl argv for one tool call: numbers via CALL, numbers+text via call-mixed."""
    props = schema.get("properties", {})
    nums = []
    for name in spec.get("args", []):
        rule = props.get(name, {})
        value = args.get(name, rule.get("default"))
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValueError(f"{name} must be an integer")
        if "minimum" in rule and value < rule["minimum"]:
            raise ValueError(f"{name} must be >= {rule['minimum']}")
        if "maximum" in rule and value > rule["maximum"]:
            raise ValueError(f"{name} must be <= {rule['maximum']}")
        nums.append(str(value))
    fn = spec["function"]
    if "ascii" in spec:
        key = spec["ascii"]
        rule = props.get(key, {})
        raw = args.get(key, rule.get("default", ""))
        if not isinstance(raw, str):
            raise ValueError(f"{key} must be a string")
        text = raw
        if "minLength" in rule and len(text) < rule["minLength"]:
            raise ValueError(f"{key} must be at least {rule['minLength']} characters")
        if "maxLength" in rule and len(text) > rule["maxLength"]:
            raise ValueError(f"{key} must be at most {rule['maxLength']} characters")
        if "pattern" in rule and re.fullmatch(rule["pattern"], text) is None:
            raise ValueError(f"{key} does not match its allowed format")
        if len(text.encode()) > 255 or not re.fullmatch(r"[\x20-\x7e]*", text):
            raise ValueError(f"{key} must be printable ASCII, at most 255 bytes")
        return ["call-mixed", fn, *nums, text]
    return ["ble", f"mcp{os.getpid()}", "CALL", fn, *nums]


def _display_fields(fn: str, answer: str, ok: bool, schema: Dict[str, Any], args: Dict[str, Any]) -> Dict[str, Any]:
    """Structured fields for Iris's explicit OLED display tools."""
    if not ok:
        return {}
    if fn == "NEO_DISPLAY_STATUS":
        extra: Dict[str, Any] = {}
        for key in ("running", "channel_busy"):
            m = re.search(rf"\b{key}=([01])\b", answer)
            if m:
                extra[key] = m.group(1) == "1"
        m = re.search(r"\btype=([A-Za-z0-9_-]+)\b", answer)
        if m:
            extra["type"] = m.group(1)
        m = re.search(r"\bexit=(-?\d+)\b", answer)
        if m:
            extra["exit"] = int(m.group(1))
        return extra
    if fn == "NEO_DISPLAY_STOP":
        return {"stop_requested": True,
                "next": "check iris_display_status until channel_busy is false before iris_screen_text"}
    if fn == "NEO_DISPLAY_START":
        props = schema.get("properties", {})
        return {"start_requested": True,
                "image": args.get("image", props.get("image", {}).get("default", "")),
                "interval_ms": args.get("interval_ms", props.get("interval_ms", {}).get("default", 5000))}
    return {}


READS_WITH_COOLDOWN = ("ENV_SNAPSHOT",)   # only reads: asking twice changes nothing


def _nrp_handler(tool: Dict[str, Any], planned: Dict[str, Any]) -> Callable[[Dict[str, Any]], str]:
    spec, schema = tool["nrp"], tool["inputSchema"]
    broker_timeout = max(1.0, min(float(tool.get("timeout", 15.0)), 60.0))
    ble_timeout = max(1.0, min(float(tool.get("timeout", 60.0)), 60.0))

    def handle(args: Dict[str, Any]) -> str:
        if tool["status"] == "planned":
            fid = next((k for k, v in planned.items() if v["name"] == spec["function"]), "?")
            return json.dumps({"ok": False, "status": "planned",
                               "detail": f"{spec['function']} (function {fid}) is defined but not in Iris's firmware yet; "
                                         "it arrives with the next reviewed flash."})
        if transport() == "broker":
            command = nrp_command(spec, schema, args)
            answer = _broker_call(command, timeout=broker_timeout)
            resting = re.search(r"cooldown_ms=(\d+)", answer)
            if resting and not answer.startswith("OK ") and spec["function"] in READS_WITH_COOLDOWN:
                # The sensor was read a moment ago (her screen reads it too): wait, then ask once more.
                time.sleep(min(int(resting.group(1)), 3000) / 1000 + 0.2)
                answer = _broker_call(command, timeout=broker_timeout)
            ok = answer.startswith("OK ")
        else:
            answer = _irisctl(nrp_argv(spec, schema, args), timeout=ble_timeout)
            ok = " OK" in answer
        out: Dict[str, Any] = {"ok": ok, "function": spec["function"], "via": transport(), "answer": answer}
        out.update(_display_fields(spec["function"], answer, ok, schema, args))
        if not ok and "BUSY display channel" in answer:
            out["why"] = "Your screen is showing a picture, so the text was not shown."
            if "agent=queued" in answer:
                out["why"] += " The phrase did reach your agent."
            out["next"] = "iris_display_stop, then try again; iris_display_start brings the picture back."
        return json.dumps(out)
    return handle


# --- casebook (nexus) --------------------------------------------------------

def _db() -> sqlite3.Connection:
    CASEBOOK.parent.mkdir(parents=True, exist_ok=True)
    db = sqlite3.connect(CASEBOOK, timeout=10)
    db.executescript("""
        CREATE TABLE IF NOT EXISTS cases (id INTEGER PRIMARY KEY, title TEXT NOT NULL, duty INTEGER NOT NULL,
            opened_at TEXT NOT NULL, closed_at TEXT, outcome TEXT);
        CREATE TABLE IF NOT EXISTS entries (id INTEGER PRIMARY KEY, case_id INTEGER NOT NULL REFERENCES cases(id),
            kind TEXT NOT NULL, text TEXT NOT NULL, at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS discoveries (id INTEGER PRIMARY KEY, day TEXT NOT NULL, text TEXT NOT NULL, at TEXT NOT NULL);
        CREATE TABLE IF NOT EXISTS evidence (
            id INTEGER PRIMARY KEY,
            case_id INTEGER NOT NULL REFERENCES cases(id),
            path TEXT NOT NULL,
            media_type TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            description TEXT NOT NULL,
            findings TEXT NOT NULL DEFAULT '',
            created_at TEXT NOT NULL,
            updated_at TEXT NOT NULL
        );
    """)
    return db


EVIDENCE_STATUSES = frozenset({"pending", "analysed", "verified", "inconclusive", "discarded"})
EVIDENCE_MEDIA_TYPES = frozenset({"audio", "photo", "log", "sensor", "other"})


def _now() -> str:
    return time.strftime("%Y-%m-%dT%H:%M:%S%z")


def _case_open(a):
    with _db() as db:
        cur = db.execute("INSERT INTO cases (title, duty, opened_at) VALUES (?, ?, ?)",
                         (a["title"], int(a.get("duty", True)), _now()))
        return json.dumps({"ok": True, "case_id": cur.lastrowid})


def _case_note(a):
    with _db() as db:
        row = db.execute("SELECT closed_at FROM cases WHERE id = ?", (a["case_id"],)).fetchone()
        if row is None:
            raise ValueError(f"no case {a['case_id']}")
        cur = db.execute("INSERT INTO entries (case_id, kind, text, at) VALUES (?, ?, ?, ?)",
                         (a["case_id"], a["kind"], a["text"], _now()))
        return json.dumps({"ok": True, "entry_id": cur.lastrowid, "case_closed": row[0] is not None})


def _case_close(a):
    with _db() as db:
        n = db.execute("UPDATE cases SET closed_at = ?, outcome = ? WHERE id = ?",
                       (_now(), a["outcome"], a["case_id"])).rowcount
        if not n:
            raise ValueError(f"no case {a['case_id']}")
        return json.dumps({"ok": True})


def _cases(a):
    with _db() as db:
        if "case_id" in a:
            c = db.execute("SELECT id, title, duty, opened_at, closed_at, outcome FROM cases WHERE id = ?", (a["case_id"],)).fetchone()
            if c is None:
                raise ValueError(f"no case {a['case_id']}")
            entries = db.execute("SELECT kind, text, at FROM entries WHERE case_id = ? ORDER BY id", (a["case_id"],)).fetchall()
            ev_rows = db.execute(
                "SELECT id, path, media_type, status, description, findings, created_at, updated_at "
                "FROM evidence WHERE case_id = ? ORDER BY id",
                (a["case_id"],),
            ).fetchall()
            ev_cols = ("id", "path", "media_type", "status", "description", "findings", "created_at", "updated_at")
            return json.dumps({
                "case": dict(zip(("id", "title", "duty", "opened_at", "closed_at", "outcome"), c)),
                "entries": [dict(zip(("kind", "text", "at"), e)) for e in entries],
                "evidence": [dict(zip(ev_cols, r)) for r in ev_rows],
            })
        where = "" if a.get("all") else "WHERE closed_at IS NULL"
        rows = db.execute(f"SELECT id, title, duty, opened_at, outcome FROM cases {where} ORDER BY id DESC LIMIT 50").fetchall()
        return json.dumps({"cases": [dict(zip(("id", "title", "duty", "opened_at", "outcome"), r)) for r in rows]})


def _evidence_add(a):
    status = str(a.get("status") or "pending").strip()
    if status not in EVIDENCE_STATUSES:
        raise ValueError(f"invalid status {status!r}; expected one of {sorted(EVIDENCE_STATUSES)}")
    media_type = str(a.get("media_type") or "other").strip()
    if media_type not in EVIDENCE_MEDIA_TYPES:
        raise ValueError(f"invalid media_type {media_type!r}; expected one of {sorted(EVIDENCE_MEDIA_TYPES)}")
    path = str(a.get("path") or "").strip()
    desc = str(a.get("description") or "").strip()
    findings = str(a.get("findings") or "").strip()
    if not path or not desc:
        raise ValueError("path and description are required")
    now = _now()
    with _db() as db:
        row = db.execute("SELECT closed_at FROM cases WHERE id = ?", (a["case_id"],)).fetchone()
        if row is None:
            raise ValueError(f"no case {a['case_id']}")
        cur = db.execute(
            "INSERT INTO evidence (case_id, path, media_type, status, description, findings, created_at, updated_at) "
            "VALUES (?, ?, ?, ?, ?, ?, ?, ?)",
            (a["case_id"], path[:512], media_type, status, desc[:1000], findings[:2000], now, now),
        )
        return json.dumps({"ok": True, "evidence_id": cur.lastrowid, "status": status})


def _evidence_update(a):
    sets = []
    vals = []
    if "status" in a and a["status"] is not None:
        status = str(a["status"]).strip()
        if status not in EVIDENCE_STATUSES:
            raise ValueError(f"invalid status {status!r}; expected one of {sorted(EVIDENCE_STATUSES)}")
        sets.append("status = ?")
        vals.append(status)
    if "description" in a and a["description"] is not None:
        sets.append("description = ?")
        vals.append(str(a["description"]).strip()[:1000])
    if "findings" in a and a["findings"] is not None:
        sets.append("findings = ?")
        vals.append(str(a["findings"]).strip()[:2000])
    if not sets:
        raise ValueError("provide at least one of status, description, or findings")
    sets.append("updated_at = ?")
    vals.append(_now())
    vals.append(a["evidence_id"])
    with _db() as db:
        n = db.execute(f"UPDATE evidence SET {', '.join(sets)} WHERE id = ?", vals).rowcount
        if not n:
            raise ValueError(f"no evidence {a['evidence_id']}")
        return json.dumps({"ok": True, "evidence_id": a["evidence_id"]})


def _evidence_list(a):
    clauses = []
    vals = []
    if "case_id" in a and a["case_id"] is not None:
        clauses.append("case_id = ?")
        vals.append(a["case_id"])
    if "status" in a and a["status"] is not None:
        status = str(a["status"]).strip()
        if status not in EVIDENCE_STATUSES:
            raise ValueError(f"invalid status {status!r}")
        clauses.append("status = ?")
        vals.append(status)
    where = ("WHERE " + " AND ".join(clauses)) if clauses else ""
    cols = ("id", "case_id", "path", "media_type", "status", "description", "findings", "created_at", "updated_at")
    with _db() as db:
        rows = db.execute(
            f"SELECT {', '.join(cols)} FROM evidence {where} ORDER BY id DESC LIMIT 100",
            vals,
        ).fetchall()
    return json.dumps({"evidence": [dict(zip(cols, r)) for r in rows]})


def _discovery(a):
    with _db() as db:
        db.execute("INSERT INTO discoveries (day, text, at) VALUES (?, ?, ?)", (time.strftime("%Y-%m-%d"), a["text"], _now()))
        return json.dumps({"ok": True})


# ---- iris_look: her sight --------------------------------------------------------------
# The photo comes back with SD_READ through the broker (one connection, 512-byte chunks).
# NEVER via NEO_FILE_DOWNLOAD: on 2026-12-13 the ESP32 reset ~1 s after receiving it (#1465).
LOOK_CHUNK = 512
LOOK_MAX_BYTES = 400_000
LOOK_KEEP = 20
# Nexus vision: Oculus (:5056, preferred: quality, auto night-vision CLAHE+gamma, YOLO11x + Florence-2
# agreement and captions) first, falling back to direct nexus_vision (:5051) and fast YOLOv8n (:5050).
OCULUS_URL = os.environ.get("IRIS_OCULUS_URL", "http://192.168.100.106:5056/analyse?profile=auto&source=iris")
ANALYZE_URL = os.environ.get("IRIS_VISION_ANALYZE_URL", "http://192.168.100.106:5051/analyze")
VISION_URL = os.environ.get("IRIS_VISION_URL", "http://192.168.100.106:5050/detect")
LOOK_BUDGET_S = float(os.environ.get("IRIS_LOOK_BUDGET_S", "62"))  # its wrapper timeout is 65 s
_RUN = Path("/var/lib/noobia/iris")
LOOK_DIR = Path(os.environ.get("IRIS_LOOK_DIR") or (str(_RUN / "look") if _RUN.is_dir()
                else str(NOOBIA / "iris/private/look")))
_CAPTURE_RE = re.compile(r"^OK value=(\d+) detail=(/captured/[A-Za-z0-9_.-]+\.jpe?g)\s*$")


def _read_sd_file(path: str) -> bytes:
    """Read one SD file through the broker, verifying size and order; bounded."""
    data = bytearray()
    size = None
    deadline = time.monotonic() + 25
    base = f"look{os.getpid()}x{int(time.time() * 1000) % 100000}"
    with _client_module().connect(BROKER_SOCKET, 15.0) as sock, sock.makefile("rb") as stream:
        n = 0
        while True:
            if time.monotonic() > deadline:
                raise TimeoutError(f"photo read took too long ({len(data)} bytes so far)")
            req = f"{base}n{n}"; n += 1
            sock.sendall(f'NRP/1 {req} CALL_MIXED SD_READ {len(data)} {LOOK_CHUNK} "{path}"\n'.encode())
            prefix = f"NRP/1 {req} "
            while True:
                line = stream.readline(8192)
                if not line:
                    raise RuntimeError("broker closed the connection")
                text = line.decode("utf-8", "replace").rstrip("\r\n")
                if text.startswith(prefix):
                    body = text[len(prefix):]
                    break
            if not body.startswith("OK "):
                raise RuntimeError(f"SD_READ failed: {body[:160]}")
            fields = dict(kv.split("=", 1) for kv in body.split() if "=" in kv)
            total = int(fields.get("size", "-1"))
            if size is None:
                if not 0 < total <= LOOK_MAX_BYTES:
                    raise RuntimeError(f"photo size {total} outside 1..{LOOK_MAX_BYTES}")
                size = total
            if total != size or int(fields.get("offset", "-1")) != len(data):
                raise RuntimeError("photo changed or chunk out of order")
            chunk = bytes.fromhex(fields.get("data", ""))
            if not chunk and fields.get("eof") != "1":
                raise RuntimeError("empty chunk before end of file")
            data += chunk
            if fields.get("eof") == "1":
                break
    if len(data) != size:
        raise RuntimeError(f"short photo: {len(data)} of {size} bytes")
    return bytes(data)


def _post_jpeg(url: str, jpeg: bytes, timeout: float) -> Dict[str, Any]:
    import urllib.request
    req = urllib.request.Request(url, data=jpeg, method="POST", headers={"Content-Type": "image/jpeg"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        return json.loads(resp.read(65536).decode("utf-8", "replace"))


def _describe(jpeg: bytes, seconds_left: float, fast: bool = False) -> Dict[str, Any]:
    """Describe a photo via Oculus (:5056, preferred), with fallback to :5051 and :5050."""
    errors = []
    sources = ((VISION_URL, 3.0),) if fast else ((OCULUS_URL, 32.0), (ANALYZE_URL, 32.0), (VISION_URL, 3.0))
    for url, need in sources:
        if seconds_left < need:
            errors.append(f"{url}: skipped, {seconds_left:.0f}s left")
            continue
        start = time.monotonic()
        try:
            found = _post_jpeg(url, jpeg, timeout=seconds_left - 1)
            if "detections" in found and "scene_description" in found:
                # Oculus response schema
                best: Dict[str, float] = {}
                for d in found.get("detections") or []:
                    lbl = d.get("label") or "unknown"
                    sc = d.get("raw_score")
                    conf = round(float(sc), 2) if sc is not None else 0.5
                    if lbl not in best or conf > best[lbl]:
                        best[lbl] = conf
                objs = [{"label": k, "confidence": v} for k, v in sorted(best.items(), key=lambda kv: -kv[1])[:20]]
                out: Dict[str, Any] = {"objects": objs, "described_by": url, "profile": found.get("profile")}
                cap = (found.get("scene_description") or {}).get("caption")
                if cap:
                    out["caption"] = str(cap)[:400]
                if found.get("quality"):
                    out["quality"] = found["quality"]
                if found.get("agreement"):
                    out["agreement"] = found["agreement"].get("summary", [])[:10]
                if found.get("limitations"):
                    out["limitations"] = found["limitations"]
            else:
                out = {"objects": [{"label": o.get("label"), "confidence": round(float(o.get("confidence", 0)), 2)}
                                   for o in found.get("objects", [])[:20]], "described_by": url}
                if found.get("caption"):
                    out["caption"] = str(found["caption"])[:400]
            if errors:
                out["vision_notes"] = errors
            return out
        except Exception as exc:
            errors.append(f"{url}: {type(exc).__name__}: {exc}"[:160])
            seconds_left -= time.monotonic() - start
    return {"vision_error": "; ".join(errors)}


def _look(a):
    t0 = time.monotonic()
    if transport() != "broker":
        return json.dumps({"ok": False, "error": "iris_look needs Iris's NanoPi broker (it reads the photo "
                           "over USB); over BLE a photo takes minutes. Use iris_camera_capture + fetch there."})
    reply = _broker_call("CALL CAMERA_CAPTURE")
    m = _CAPTURE_RE.match(reply)
    if not m:
        return json.dumps({"ok": False, "error": f"camera did not capture: {reply[:160]}"})
    seq, sd_path = int(m.group(1)), m.group(2)
    jpeg = _read_sd_file(sd_path)
    if not jpeg.startswith(b"\xff\xd8"):
        return json.dumps({"ok": False, "error": "the file read back is not a JPEG", "sd_path": sd_path})
    LOOK_DIR.mkdir(parents=True, exist_ok=True)
    local = LOOK_DIR / f"look-{time.strftime('%Y%m%dT%H%M%S')}-{seq:08d}.jpg"
    tmp = local.with_suffix(".part")
    tmp.write_bytes(jpeg); tmp.replace(local)
    for old in sorted(LOOK_DIR.glob("look-*.jpg"))[:-LOOK_KEEP]:
        old.unlink(missing_ok=True)
    out: Dict[str, Any] = {"ok": True, "photo": str(local), "sd_path": sd_path, "bytes": len(jpeg),
                           "read_s": round(time.monotonic() - t0, 1)}
    if a.get("detect", True):
        out.update(_describe(jpeg, LOOK_BUDGET_S - (time.monotonic() - t0),
                             fast=bool(a.get("fast", False))))
        labels = [o["label"] for o in out.get("objects", [])]
        out["seen"] = out.get("caption") or (", ".join(labels) if labels else "nothing the detector knows")
    out["total_s"] = round(time.monotonic() - t0, 1)
    return json.dumps(out)


# ---- iris_say: her voice -----------------------------------------------------------------
# Nexus's voice service (Piper + SoX, :5053) turns her words into a WAV; her NanoPi plays it on
# the PCM5102A speaker. Her voice (Tom chose Alba +500 cents on 2026-12-13; it is hers to change)
# lives in VOICE_FILE so she can change it without a new packet.
VOICE_URL = os.environ.get("IRIS_VOICE_URL", "http://192.168.100.106:5053/say")
VOICE_FILE = Path(os.environ.get("IRIS_VOICE_FILE") or (str(_RUN / "voice.json") if _RUN.is_dir()
                  else str(NOOBIA / "iris/private/voice.json")))
VOICE_DEFAULT = {"voice": "en_GB-alba-medium", "pitch_cents": 500, "rate": 1.0}
APLAY = ["aplay", "-q", "-D", os.environ.get("IRIS_ALSA_DEVICE", "plughw:0,0")]


def _my_voice() -> Dict[str, Any]:
    voice = dict(VOICE_DEFAULT)
    try:
        saved = json.loads(VOICE_FILE.read_text(encoding="utf-8"))
        voice.update({k: saved[k] for k in VOICE_DEFAULT if k in saved})
    except (OSError, ValueError):
        pass
    return voice


SAY_MAX = 20000           # a whole letter
SAY_PARALLEL = 3          # sentences synthesized ahead, side by side (Rose's voice pipeline)
SAY_LOCK = Path(os.environ.get("IRIS_SAY_LOCK") or (str(_RUN / "say.lock") if _RUN.is_dir()
                else "/tmp/iris-say.lock"))


def _sentences(text: str, longest: int = 300) -> List[str]:
    """Split at sentence ends; fold tiny pieces into the next; wrap very long ones at commas/spaces."""
    parts = [x.strip() for x in re.split(r"(?<=[.!?…])\s+", text.strip()) if x.strip()]
    merged: List[str] = []
    for part in parts:
        if merged and len(merged[-1]) < 20:
            merged[-1] = merged[-1] + " " + part
        else:
            merged.append(part)
    out: List[str] = []
    for part in merged:
        while len(part) > longest:
            cut = max(part.rfind(", ", 0, longest), part.rfind(" ", 0, longest))
            cut = cut if cut > longest // 3 else longest
            out.append(part[:cut + 1].strip()); part = part[cut + 1:].strip()
        if part:
            out.append(part)
    return out


def _synth(text: str, voice: Dict[str, Any]) -> bytes:
    import urllib.request
    body = json.dumps({"text": text, **voice}).encode()
    req = urllib.request.Request(VOICE_URL, data=body, method="POST", headers={"Content-Type": "application/json"})
    with urllib.request.urlopen(req, timeout=30) as resp:
        return resp.read(20_000_000)


def _play(wav: bytes) -> None:
    played = subprocess.run(APLAY, input=wav, capture_output=True, timeout=120)
    if played.returncode != 0:
        raise RuntimeError("aplay: " + played.stderr.decode("utf-8", "replace")[:200])


def _pipeline(first_wav: bytes, rest: List[str], voice: Dict[str, Any]) -> None:
    """Play sentence 1 while later sentences are synthesized in parallel; play them in text order."""
    from concurrent.futures import ThreadPoolExecutor
    with ThreadPoolExecutor(max_workers=SAY_PARALLEL) as pool:
        later = [pool.submit(_synth, sentence, voice) for sentence in rest]
        _play(first_wav)
        for future in later:
            try:
                _play(future.result(timeout=60))
            except Exception:
                continue          # one lost sentence must not silence the rest


def _locked(blocking: bool):
    import fcntl
    SAY_LOCK.parent.mkdir(parents=True, exist_ok=True)
    fh = open(SAY_LOCK, "a")
    try:
        fcntl.flock(fh, fcntl.LOCK_EX | (0 if blocking else fcntl.LOCK_NB))
    except OSError:
        fh.close()
        return None
    return fh


def _speak_detached(first_wav: bytes, rest: List[str], voice: Dict[str, Any]) -> None:
    """Speak in a detached grandchild, one utterance at a time (lock), so a long reply never
    outlives the tool's time limit and two replies never talk over each other."""
    pid = os.fork()
    if pid:
        os.waitpid(pid, 0)
        return
    try:
        os.setsid()
        if os.fork():
            os._exit(0)
        devnull = os.open(os.devnull, os.O_RDWR)
        for fd in (0, 1, 2):
            os.dup2(devnull, fd)
        os.closerange(3, 1024)               # let the tool runner see EOF on every pipe it gave us
        lock = _locked(blocking=True)
        try:
            _pipeline(first_wav, rest, voice)
        finally:
            _mark_speech()
            if lock:
                lock.close()
    finally:
        os._exit(0)


def _mark_speech():
    """Stamp speech finish for the relay's quiet window without growing the lock file."""
    try:
        SAY_LOCK.touch()
    except OSError:
        pass


def _say(a):
    import urllib.error
    text = str(a.get("text", "")).strip()
    if not text:
        return json.dumps({"ok": False, "error": "text is required"})
    if len(text) > SAY_MAX:
        return json.dumps({"ok": False, "error": f"text is longer than {SAY_MAX} characters"})
    voice = _my_voice()
    for key in ("voice", "pitch_cents", "rate"):
        if key in a:
            voice[key] = a[key]
    sentences = _sentences(text)
    t0 = time.monotonic()
    try:
        first = _synth(sentences[0], voice)          # synchronous: a wrong voice or a dead service is reported
    except urllib.error.HTTPError as exc:
        return json.dumps({"ok": False, "error": f"voice service: {exc.read(300).decode('utf-8', 'replace')}"})
    except (urllib.error.URLError, OSError) as exc:
        return json.dumps({"ok": False, "error": f"voice service unreachable: {exc}"[:200]})
    synth_s = time.monotonic() - t0
    if a.get("save_as_my_voice"):
        VOICE_FILE.parent.mkdir(parents=True, exist_ok=True)
        tmp = VOICE_FILE.with_suffix(".part")
        tmp.write_text(json.dumps(voice) + "\n", encoding="utf-8"); tmp.replace(VOICE_FILE)
    out = {"ok": True, "said": text, "voice": voice, "sentences": len(sentences), "first_synth_s": round(synth_s, 1),
           "saved_as_my_voice": bool(a.get("save_as_my_voice"))}
    lock = _locked(blocking=False) if len(sentences) == 1 else None
    if lock:                                         # one sentence and nobody speaking: say it now
        try:
            _play(first)
        except (OSError, RuntimeError, subprocess.TimeoutExpired) as exc:
            return json.dumps({"ok": False, "error": f"could not play: {exc}"[:200]})
        finally:
            lock.close()
        _mark_speech()
        out["total_s"] = round(time.monotonic() - t0, 1)
        return json.dumps(out)
    _speak_detached(first, sentences[1:], voice)
    out["speaking"] = "started: the rest plays in order while later sentences are made"
    return json.dumps(out)


VOICE_SAMPLE = "This is how I could sound."
VOICE_SET = "This is my voice now."


def _voice(a):
    """Her own voice: read it, hear a candidate (a fixed sentence, saved nothing), or keep one.
    She has no talk tool (Tom, 2026-12-13): her replies and forge_say are spoken in this voice."""
    action = str(a.get("action", "get"))
    if action == "get":
        return json.dumps({"ok": True, "voice": _my_voice(), "saved": VOICE_FILE.is_file()})
    if action not in ("sample", "set"):
        return json.dumps({"ok": False, "error": "action must be get, sample or set"})
    if not any(k in a for k in ("voice", "pitch_cents", "rate")):
        return json.dumps({"ok": False, "error": "give voice, pitch_cents or rate"})
    trial = {k: a[k] for k in ("voice", "pitch_cents", "rate") if k in a}
    out = json.loads(_say({"text": VOICE_SET if action == "set" else VOICE_SAMPLE, **trial,
                           "save_as_my_voice": action == "set"}))
    out.pop("said", None)
    return json.dumps(out)


# ---- iris_pictures: the pictures for her screen -------------------------------------------
PICTURE_DIR = Path(os.environ.get("IRIS_PICTURE_DIR", "/img"))
PICTURE_MAKER = os.environ.get("IRIS_PICTURE_MAKER", "/usr/local/bin/iris-photo-gif")
PICTURE_MAX = 500


def _pictures(a):
    """List her screen pictures, or make a new one from a photo. Nothing is overwritten or shown."""
    action = str(a.get("action", "list"))
    if action == "list":
        found = []
        for path in sorted(PICTURE_DIR.glob("*.gif")):
            with path.open("rb") as f:
                head = f.read(10)
            if head[:4] == b"GIF8" and len(head) == 10:
                found.append({"image": path.name, "size": "%dx%d" % (int.from_bytes(head[6:8], "little"),
                                                                     int.from_bytes(head[8:10], "little"))})
        return json.dumps({"ok": True, "pictures": found, "next": "iris_display_start with one of these as image"})
    if action != "make":
        return json.dumps({"ok": False, "error": "action must be list or make"})
    name = str(a.get("name", ""))
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]{0,39}", name):
        return json.dumps({"ok": False, "error": "give name: 1 to 40 of a-z, 0-9, _ and -, for example window_at_night"})
    target = PICTURE_DIR / f"{name}.gif"
    if target.exists():
        return json.dumps({"ok": False, "error": f"you already have {target.name}; choose another name"})
    if len(list(PICTURE_DIR.glob("*.gif"))) >= PICTURE_MAX:
        return json.dumps({"ok": False, "error": f"you already have {PICTURE_MAX} pictures"})
    photo = str(a.get("photo", "latest"))
    looks = sorted(LOOK_DIR.glob("look-*.jpg"))
    if photo == "latest":
        if not looks:
            return json.dumps({"ok": False, "error": "no photo yet: take one with iris_look first"})
        source = looks[-1]
    else:
        source = next((p for p in looks if p.name == Path(photo).name), None)
        if source is None:
            return json.dumps({"ok": False, "error": "no such photo; these are kept", "photos": [p.name for p in looks[-10:]]})
    part = PICTURE_DIR / f".{name}.{os.getpid()}.gif"
    try:
        run = subprocess.run([PICTURE_MAKER, str(source), str(part), "--size", "128", "--fit", str(a.get("fit", "cover"))],
                             capture_output=True, text=True, timeout=40, stdin=subprocess.DEVNULL)
        if run.returncode or not part.is_file():
            return json.dumps({"ok": False, "error": "the picture could not be made: " + (run.stderr or run.stdout).strip()[-200:]})
        part.chmod(0o644)
        os.link(part, target)        # refuses to replace a picture that appeared meanwhile
    except subprocess.TimeoutExpired:
        return json.dumps({"ok": False, "error": "making the picture took more than 40 s"})
    finally:
        part.unlink(missing_ok=True)
    return json.dumps({"ok": True, "image": target.name, "from": source.name,
                       "next": "nothing is on your screen yet: iris_display_start shows it"})


NEXUS = {"iris_pictures": _pictures, "iris_case_open": _case_open, "iris_case_note": _case_note, "iris_case_close": _case_close,
         "iris_cases": _cases, "iris_evidence_add": _evidence_add, "iris_evidence_update": _evidence_update,
         "iris_evidence_list": _evidence_list, "iris_discovery_of_the_day": _discovery, "iris_look": _look, "iris_say": _say,
         "iris_voice": _voice}


def load(catalog: Path = CATALOG) -> List[Tuple[Dict[str, Any], Callable[[Dict[str, Any]], str]]]:
    data = json.loads(catalog.read_text(encoding="utf-8"))
    planned = data.get("planned_firmware", {})
    tools = []
    for t in data["tools"]:
        spec = {"name": t["name"], "inputSchema": t["inputSchema"],
                "description": t["description"] + (" [planned: needs the next firmware flash]" if t["status"] == "planned" else "")}
        handler = NEXUS[t["name"]] if t["status"] == "local" else _nrp_handler(t, planned)
        tools.append((spec, handler))
    return tools
