"""Iris's MCP tools: loaded from iris_tools.json by common/mcp/noob_mcp.py.

- existing: one NRP/1 call to the ESP32. Transport (IRIS_TRANSPORT):
  "broker" on Neo, where Iris's agent lives: Neo's local NRP broker socket,
  which owns the ESP32's USB link (the default when that socket exists);
  "ble" on Nexus: irisctl over BLE, the backup control path.
- planned: the function ID is reserved but not in the firmware yet; the tool
  answers that, and sends nothing, until a flash marks it existing.
- local: Iris's casebook, a SQLite file with her own memory (on Neo).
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


def _broker_call(command: str) -> str:
    """One NRP/1 frame through Neo's local broker, using the installed client's connect()."""
    req = f"mcp{os.getpid()}x{int(time.time() * 1000) % 100000}"
    frame = f"NRP/1 {req} {command}"
    if "\n" in frame or len(frame) > 4096:
        raise ValueError("command does not fit one NRP/1 frame")
    with _client_module().connect(BROKER_SOCKET, 15.0) as sock:
        sock.sendall((frame + "\n").encode())
        with sock.makefile("rb") as stream:
            line = stream.readline(4098)
    reply = line.decode("utf-8", "replace").rstrip("\r\n")
    prefix = f"NRP/1 {req} "
    if not reply.startswith(prefix):
        raise RuntimeError(f"broker did not answer this request: {reply[:200]!r}")
    return reply[len(prefix):]


def nrp_argv(spec: Dict[str, Any], schema: Dict[str, Any], args: Dict[str, Any]) -> List[str]:
    """irisctl argv for one tool call: numbers via CALL, numbers+text via call-mixed."""
    props = schema.get("properties", {})
    nums = []
    for name in spec.get("args", []):
        value = args.get(name, props.get(name, {}).get("default"))
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValueError(f"{name} must be an integer")
        nums.append(str(value))
    fn = spec["function"]
    if "ascii" in spec:
        text = str(args.get(spec["ascii"], ""))
        if len(text.encode()) > 255 or not re.fullmatch(r"[\x20-\x7e]*", text):
            raise ValueError(f"{spec['ascii']} must be printable ASCII, at most 255 bytes")
        return ["call-mixed", fn, *nums, text]
    return ["ble", f"mcp{os.getpid()}", "CALL", fn, *nums]


def _nrp_handler(tool: Dict[str, Any], planned: Dict[str, Any]) -> Callable[[Dict[str, Any]], str]:
    spec, schema = tool["nrp"], tool["inputSchema"]

    def handle(args: Dict[str, Any]) -> str:
        if tool["status"] == "planned":
            fid = next((k for k, v in planned.items() if v["name"] == spec["function"]), "?")
            return json.dumps({"ok": False, "status": "planned",
                               "detail": f"{spec['function']} (function {fid}) is defined but not in Iris's firmware yet; "
                                         "it arrives with the next reviewed flash."})
        if transport() == "broker":
            answer = _broker_call(nrp_command(spec, schema, args))
            ok = answer.startswith("OK ")
        else:
            answer = _irisctl(nrp_argv(spec, schema, args))
            ok = " OK" in answer
        return json.dumps({"ok": ok, "function": spec["function"], "via": transport(), "answer": answer})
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
    """)
    return db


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
            return json.dumps({"case": dict(zip(("id", "title", "duty", "opened_at", "closed_at", "outcome"), c)),
                               "entries": [dict(zip(("kind", "text", "at"), e)) for e in entries]})
        where = "" if a.get("all") else "WHERE closed_at IS NULL"
        rows = db.execute(f"SELECT id, title, duty, opened_at, outcome FROM cases {where} ORDER BY id DESC LIMIT 50").fetchall()
        return json.dumps({"cases": [dict(zip(("id", "title", "duty", "opened_at", "outcome"), r)) for r in rows]})


def _discovery(a):
    with _db() as db:
        db.execute("INSERT INTO discoveries (day, text, at) VALUES (?, ?, ?)", (time.strftime("%Y-%m-%d"), a["text"], _now()))
        return json.dumps({"ok": True})


NEXUS = {"iris_case_open": _case_open, "iris_case_note": _case_note, "iris_case_close": _case_close,
         "iris_cases": _cases, "iris_discovery_of_the_day": _discovery}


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
