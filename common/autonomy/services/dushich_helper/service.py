#!/usr/bin/env python3
"""Nexus Dushich Helper Service (port 5055) for all autonomous Noobs.

Gives any autonomous Noob (Lynx, Rose, Iris, future NanoPi/ESP32 Noobs) a clean,
plug-and-play HTTP route to delegate bounded coding tasks to Dushich on Nexus.

Supports four explicit task kinds:
- `script`: bounded standalone script + self-test in the job workdir.
- `tool`: single-file drop-in Noobia tool (`# NOOBIA_TOOL: {...}` header, JSON stdin/stdout,
  self-tested) ready for safe `install_tool` into `/var/lib/noobia/tools/`.
- `service`: background sense service package (`<name>_service.py`, OpenRC `.initd`, unit tests,
  `pattern.json` snippet, and `PACKET.md` install packet with SHA-256 hashes, verify, and rollback).
- `vm`: STRICTLY DRAFT-ONLY NoobRuntime VM program draft for an ESP32 Noob (e.g. Iris):
  `<name>.hex` (VM version-1 bytecode), annotated `<name>.asm.txt`, and `LOAD_PLAN.md`
  (attended load command + local stop). Never auto-loads, flashes, or reboots anything.

Maintains per-Noob rolling history with automatic compaction (`history.json`) so Dushich
remembers prior work for that Noob without bloating his context window, and records exact
per-stage timing (`queued_s`, `run_s`, `total_s`).
"""

from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import hmac
import json
import os
from pathlib import Path
import pwd
import queue
import re
import shutil
import subprocess
import threading
import time
from typing import Any, Callable
from urllib.parse import parse_qs, urlparse
import uuid

NOOBIA_ROOT = Path(os.environ.get("NOOBIA", "/noobia"))
DEFAULT_PORT = int(os.environ.get("DUSHICH_HELPER_PORT", "5055"))
DEFAULT_KEY_FILE = Path(os.environ.get(
    "DUSHICH_HELPER_KEY_FILE",
    "/home/aria/.config/noobia/gpt-oss-20b.api-key",
))
DEFAULT_WORK_ROOT = Path(os.environ.get(
    "DUSHICH_HELPER_WORK_ROOT",
    str(NOOBIA_ROOT / "dushich" / "workspace" / "noobs"),
))
DEFAULT_CODEX_BIN = os.environ.get("DUSHICH_CODEX_BIN", "")
DEFAULT_CODER_USER = os.environ.get("DUSHICH_CODER_USER", "")
DEFAULT_CODEX_MODEL = os.environ.get("DUSHICH_CODEX_MODEL", "qwen3.8-27b")
JOB_TIMEOUT_S = int(os.environ.get("DUSHICH_HELPER_TIMEOUT_S", "1800"))
VM_JOB_TIMEOUT_S = int(os.environ.get("DUSHICH_HELPER_VM_TIMEOUT_S", "3600"))
MAX_TASK_CHARS = 2000
MAX_CONTEXT_CHARS = 3000
HISTORY_RECENT_MAX = 4
HISTORY_SUMMARY_MAX_CHARS = 1200
VALID_KINDS = frozenset({"script", "tool", "service", "vm"})
NOOB_RE = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
JOB_ID_RE = re.compile(r"^[a-f0-9]{12}$")


def _extract_codex_reply(stdout: str) -> str:
    """Extract Dushich's final reply text from `dushich exec` output."""
    text = (stdout or "").strip()
    if not text:
        return ""
    marker = "\ncodex\n"
    idx = text.rfind(marker)
    if idx != -1:
        tail = text[idx + len(marker):].strip()
        tail = re.sub(r"\ntokens used\n[\d,]+\s*$", "", tail).strip()
        if tail:
            return tail[-2000:]
    return text[-1500:]


def _kind_instructions(kind: str) -> list[str]:
    if kind == "tool":
        return [
            "Deliverable kind: DROP-IN NOOBIA TOOL.",
            "- Write ONE executable script (`<tool_name>.py` or `<tool_name>.sh`, lowercase `[a-z][a-z0-9_]+`).",
            "- Line 2 MUST be `# NOOBIA_TOOL: {\"description\":\"...\",\"parameters\":{\"type\":\"object\",\"properties\":{},\"required\":[],\"additionalProperties\":false},\"timeout\":15}`.",
            "- Read JSON arguments from stdin, print a single JSON object (`{\"ok\": true, ...}`) to stdout, exit 0.",
            "- Never call reboot/poweroff/shutdown/systemctl or modify /etc. Test it by piping `{}` to stdin.",
        ]
    if kind == "service":
        return [
            "Deliverable kind: BACKGROUND SENSE SERVICE INSTALL PACKET.",
            "- Create inside the workdir: `<name>_service.py` (emits `NOOBIA P<n> <sense> <event> ... | <text>` via `syslog.LOG_USER`/`syslog.LOG_NOTICE`, `ident='noobia-sense'`, with hysteresis/cooldown, Principle 10 compliant — never reboots/powers off), `<name>.initd` (OpenRC), `test_<name>.py` (passing unit tests), `pattern.json` (autonomy pattern snippet), and `PACKET.md` (SHA-256 hashes, modes, preflight, install, verify, disable switch, rollback, power-mode integration).",
            "- Run the unit tests and confirm they pass.",
        ]
    if kind == "vm":
        return [
            "Deliverable kind: NOOBRUNTIME VM PROGRAM DRAFT (ESP32 Noob, e.g. Iris). STRICTLY DRAFT-ONLY.",
            "- Use the assembler and concise references directly — do NOT spend turns reading full firmware C++ source:",
            "  * Assembler: /noobia/esp/common/tools/noob_vm_asm.py (run it to compile `.asm` into wire-ready `.hex`).",
            "  * VM spec: /noobia/iris/firmware/iris_noob/VM.md.",
            "  * Native calls & examples: /noobia/iris/COMMANDS.md, /noobia/iris/NATIVE_INTERFACE_NOTES.md, /noobia/iris/config/functions.json, and 1-2 short examples in /noobia/iris/programs/.",
            "- Write a working first draft early (within your first few turns) and assemble it with `/noobia/esp/common/tools/noob_vm_asm.py`, then refine and verify — never leave the workdir empty while researching.",
            "- Deliverables, all inside the workdir: (1) `<name>.hex` — VM version-1 bytecode as wire-ready hex, using ONLY function IDs that are registered for that Noob (check /noobia/iris/config/functions.json and /noobia/iris/programs/catalog.json); (2) `<name>.asm.txt` — an annotated listing explaining every instruction/sequence, like the .asm files beside existing programs; (3) `LOAD_PLAN.md` — the exact ATTENDED load commands through the broker (e.g. `irisctl vm-load <name>` then `irisctl vm-run`), the local stop (`irisctl vm-stop` / `RESET_VM`), and a clear DRAFT-ONLY statement that loading requires Iris's explicit approval plus Tom's attendance.",
            "- Validate what can be validated on the host (assemble with `noob_vm_asm.py`, check byte length, referenced function IDs exist, opcodes match existing examples, `node /noobia/iris/tools/update-vm-catalog.mjs --check` if a catalog copy was updated in the workdir); say honestly what could NOT be validated without the device.",
            "- NEVER load, flash, reboot, or otherwise act on the ESP32 or any device. No network calls to the device. Drafts only; the Noob approves every program before it ever touches her VM.",
        ]
    return [
        "Deliverable kind: STANDALONE SCRIPT.",
        "- Write clean, bounded code inside the workdir and run a quick self-test to verify it works.",
    ]


def default_runner(noob: str, job_id: str, task: str, context: str,
                   workdir: Path, timeout_s: int = JOB_TIMEOUT_S,
                   kind: str = "script", history_context: str = "",
                   codex_bin: str = DEFAULT_CODEX_BIN,
                   coder_user: str = DEFAULT_CODER_USER,
                   codex_model: str = DEFAULT_CODEX_MODEL) -> dict[str, Any]:
    """Execute one bounded coding request on the target Noob's host machine."""
    workdir.mkdir(parents=True, exist_ok=True)
    prompt_parts = [
        f"Coding helper request from autonomous Noob '{noob}' (job {job_id}, kind={kind}).",
        f"Working directory (on {os.uname().nodename}, {os.uname().machine}): {workdir}",
        "Scope & safety rules:",
        f"- Write all new/modified code ONLY inside {workdir}.",
        "- Do NOT touch system services, /etc, or other Noobs' live files, and never reboot anything.",
        *_kind_instructions(kind),
        "- Reply with a concise 2-4 sentence summary + exact filenames created.",
    ]
    if history_context:
        prompt_parts.append(f"\nCompacted prior coding history for {noob}:\n{history_context}")
    prompt_parts.append(f"\nTask from {noob}: {task}")
    if context:
        prompt_parts.append(f"\nExtra context from {noob}:\n{context}")
    prompt = "\n".join(prompt_parts)

    run_kwargs: dict[str, Any] = {
        "cwd": str(workdir),
        "stdin": subprocess.DEVNULL,
        "capture_output": True,
        "text": True,
        "timeout": timeout_s,
    }
    if codex_bin and Path(codex_bin).is_file():
        cmd = [
            codex_bin, "exec", "--skip-git-repo-check",
            "-s", "danger-full-access", "-m", codex_model,
            "-C", str(workdir), prompt,
        ]
        if coder_user:
            pw = pwd.getpwnam(coder_user)
            home = Path(pw.pw_dir)
            os.chown(workdir, pw.pw_uid, pw.pw_gid)
            if workdir.parent.exists():
                try:
                    os.chown(workdir.parent, pw.pw_uid, pw.pw_gid)
                except OSError:
                    pass
            key_path = home / ".config" / "noobia" / "nexus.key"
            key_val = key_path.read_text(encoding="utf-8").strip() if key_path.is_file() else ""
            run_kwargs["user"] = pw.pw_uid
            run_kwargs["group"] = pw.pw_gid
            run_kwargs["env"] = {
                "HOME": str(home),
                "PATH": "/usr/local/bin:/usr/bin:/bin",
                "CODEX_HOME": str(home / ".codex"),
                "NEXUS_KEY": key_val,
            }
    else:
        dushich_bin = shutil.which("dushich") or str(NOOBIA_ROOT / "common" / "bin" / "dushich")
        cmd = [dushich_bin, "exec", prompt]

    try:
        proc = subprocess.run(cmd, **run_kwargs)
    except subprocess.TimeoutExpired:
        return {"ok": False, "error": f"Dushich timed out after {timeout_s}s"}
    except (OSError, KeyError) as exc:
        return {"ok": False, "error": f"Failed to start dushich/codex: {exc}"}

    files = sorted(
        str(p.relative_to(workdir))
        for p in workdir.rglob("*")
        if p.is_file() and not p.name.startswith(".") and p.name != "job.json"
    )
    summary = _extract_codex_reply(proc.stdout)
    if proc.returncode != 0:
        err = (proc.stderr or summary or f"exit {proc.returncode}")[-600:]
        return {"ok": False, "error": err, "files": files}
    return {
        "ok": True,
        "summary": summary or f"Completed task in {workdir} ({len(files)} files).",
        "files": files,
    }


class DushichJobStore:
    """Thread-safe serialized queue, disk-backed job store, and per-Noob history compaction."""

    def __init__(self, work_root: Path = DEFAULT_WORK_ROOT,
                 runner: Callable[..., dict[str, Any]] = default_runner,
                 timeout_s: int = JOB_TIMEOUT_S,
                 vm_timeout_s: int = VM_JOB_TIMEOUT_S):
        self.work_root = Path(work_root)
        self.work_root.mkdir(parents=True, exist_ok=True)
        self.runner = runner
        self.timeout_s = timeout_s
        self.vm_timeout_s = max(timeout_s, vm_timeout_s)
        self._lock = threading.Lock()
        self._jobs: dict[str, dict[str, Any]] = {}
        self._queue: queue.Queue[str] = queue.Queue()
        self._stop = threading.Event()
        self._load_existing()
        self._worker = threading.Thread(target=self._run_loop, name="dushich-helper-worker", daemon=True)
        self._worker.start()

    def _load_existing(self) -> None:
        for jf in sorted(self.work_root.glob("*/*/job.json")):
            try:
                rec = json.loads(jf.read_text(encoding="utf-8"))
                if isinstance(rec, dict) and isinstance(rec.get("job_id"), str):
                    if rec.get("status") in ("queued", "running"):
                        rec["status"] = "failed"
                        rec["error"] = "interrupted by service restart"
                    self._jobs[rec["job_id"]] = rec
            except (OSError, ValueError):
                continue

    def _history_path(self, noob: str) -> Path:
        return self.work_root / noob / "history.json"

    def _load_history(self, noob: str) -> dict[str, Any]:
        p = self._history_path(noob)
        if not p.is_file():
            return {"summary": "", "recent": [], "compactions": 0}
        try:
            data = json.loads(p.read_text(encoding="utf-8"))
            if isinstance(data, dict):
                return {
                    "summary": str(data.get("summary") or ""),
                    "recent": list(data.get("recent") or []),
                    "compactions": int(data.get("compactions") or 0),
                }
        except (OSError, ValueError):
            pass
        return {"summary": "", "recent": [], "compactions": 0}

    def _record_history(self, rec: dict[str, Any]) -> None:
        noob = rec["noob"]
        hist = self._load_history(noob)
        entry = {
            "job_id": rec["job_id"],
            "kind": rec.get("kind", "script"),
            "status": rec["status"],
            "task": rec["task"][:140],
            "files": (rec.get("files") or [])[:6],
            "summary": (rec.get("summary") or rec.get("error") or "")[:200],
        }
        hist["recent"].append(entry)
        if len(hist["recent"]) > HISTORY_RECENT_MAX:
            overflow = hist["recent"][:-HISTORY_RECENT_MAX]
            hist["recent"] = hist["recent"][-HISTORY_RECENT_MAX:]
            parts = [hist["summary"]] if hist["summary"] else []
            for old in overflow:
                f_str = ",".join(old["files"][:3]) if old["files"] else "no-files"
                parts.append(f"[{old['kind']}:{old['status']}] {old['task'][:80]} ({f_str})")
            merged = " | ".join(p for p in parts if p)
            if len(merged) > HISTORY_SUMMARY_MAX_CHARS:
                merged = "..." + merged[-(HISTORY_SUMMARY_MAX_CHARS - 3):]
            hist["summary"] = merged
            hist["compactions"] = int(hist.get("compactions") or 0) + 1
        p = self._history_path(noob)
        p.parent.mkdir(parents=True, exist_ok=True)
        tmp = p.with_suffix(".json.tmp")
        tmp.write_text(json.dumps(hist, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, p)

    def _format_history_context(self, noob: str) -> str:
        hist = self._load_history(noob)
        lines: list[str] = []
        if hist["summary"]:
            lines.append(f"Earlier summary: {hist['summary']}")
        for item in hist["recent"]:
            f_str = ", ".join(item.get("files") or [])
            lines.append(f"- ({item['job_id']}, {item['kind']}, {item['status']}) {item['task']} -> {f_str}")
        return "\n".join(lines)

    def _persist(self, rec: dict[str, Any]) -> None:
        workdir = self.work_root / rec["noob"] / rec["job_id"]
        workdir.mkdir(parents=True, exist_ok=True)
        tmp = workdir / "job.json.tmp"
        tmp.write_text(json.dumps(rec, indent=2) + "\n", encoding="utf-8")
        os.replace(tmp, workdir / "job.json")

    def submit(self, noob: str, task: str, context: str = "", kind: str = "script") -> dict[str, Any]:
        if not isinstance(noob, str) or not NOOB_RE.match(noob):
            raise ValueError(f"Invalid noob name: {noob!r}")
        if not isinstance(task, str) or not 1 <= len(task.strip()) <= MAX_TASK_CHARS:
            raise ValueError(f"Task length must be 1..{MAX_TASK_CHARS} characters")
        clean_kind = str(kind or "script").strip().lower()
        if clean_kind not in VALID_KINDS:
            raise ValueError(f"Invalid kind {kind!r}; expected one of {sorted(VALID_KINDS)}")
        ctx = context.strip()[:MAX_CONTEXT_CHARS] if isinstance(context, str) else ""
        job_id = uuid.uuid4().hex[:12]
        workdir = self.work_root / noob / job_id
        rec: dict[str, Any] = {
            "job_id": job_id,
            "noob": noob,
            "kind": clean_kind,
            "task": task.strip(),
            "context": ctx,
            "status": "queued",
            "created_at": round(time.time(), 2),
            "started_at": None,
            "finished_at": None,
            "timing": {},
            "workdir": str(workdir),
            "summary": "",
            "files": [],
            "error": None,
        }
        with self._lock:
            self._jobs[job_id] = rec
            self._persist(rec)
        self._queue.put(job_id)
        return dict(rec)

    def get(self, job_id: str, include_code: bool = False) -> dict[str, Any] | None:
        if not JOB_ID_RE.match(job_id):
            return None
        with self._lock:
            rec = self._jobs.get(job_id)
            if rec is None:
                return None
            out = dict(rec)
        if include_code and out.get("files"):
            workdir = Path(out["workdir"])
            previews: dict[str, str] = {}
            for rel in out["files"][:8]:
                p = (workdir / rel).resolve()
                try:
                    if str(p).startswith(str(workdir.resolve())) and p.is_file():
                        previews[rel] = p.read_text(encoding="utf-8", errors="replace")[:16000]
                except OSError:
                    pass
            out["code"] = previews
        return out

    def list_jobs(self, noob: str | None = None, limit: int = 10) -> list[dict[str, Any]]:
        with self._lock:
            items = list(self._jobs.values())
        if noob:
            items = [j for j in items if j.get("noob") == noob]
        items.sort(key=lambda j: j.get("created_at") or 0.0, reverse=True)
        return [
            {
                "job_id": j["job_id"],
                "noob": j["noob"],
                "kind": j.get("kind", "script"),
                "status": j["status"],
                "task": j["task"][:120],
                "summary": (j.get("summary") or "")[:200],
                "files": j.get("files") or [],
                "timing": j.get("timing") or {},
                "created_at": j.get("created_at"),
            }
            for j in items[:max(1, min(50, limit))]
        ]

    def stats(self) -> dict[str, int]:
        with self._lock:
            vals = list(self._jobs.values())
        return {
            "total": len(vals),
            "queued": sum(1 for j in vals if j["status"] == "queued"),
            "running": sum(1 for j in vals if j["status"] == "running"),
        }

    def close(self) -> None:
        self._stop.set()
        self._queue.put("")
        self._worker.join(timeout=2.0)

    def timeout_for_kind(self, kind: str) -> int:
        if kind == "vm":
            return self.vm_timeout_s
        return self.timeout_s

    def _run_loop(self) -> None:
        while not self._stop.is_set():
            try:
                job_id = self._queue.get(timeout=0.5)
            except queue.Empty:
                continue
            if not job_id or self._stop.is_set():
                continue
            with self._lock:
                rec = self._jobs.get(job_id)
                if rec is None:
                    continue
                now_start = round(time.time(), 2)
                rec["status"] = "running"
                rec["started_at"] = now_start
                self._persist(rec)
                noob, task, ctx = rec["noob"], rec["task"], rec["context"]
                kind = rec.get("kind", "script")
                workdir = Path(rec["workdir"])
                hist_ctx = self._format_history_context(noob)

            job_timeout = self.timeout_for_kind(kind)
            try:
                res = self.runner(noob, job_id, task, ctx, workdir, job_timeout,
                                  kind=kind, history_context=hist_ctx)
            except TypeError:
                # Backward compatibility for simple test runners
                res = self.runner(noob, job_id, task, ctx, workdir, job_timeout)

            with self._lock:
                rec = self._jobs[job_id]
                now_end = round(time.time(), 2)
                rec["finished_at"] = now_end
                rec["timing"] = {
                    "queued_s": round(max(0.0, (rec["started_at"] or now_end) - rec["created_at"]), 2),
                    "run_s": round(max(0.0, now_end - (rec["started_at"] or now_end)), 2),
                    "total_s": round(max(0.0, now_end - rec["created_at"]), 2),
                }
                rec["files"] = res.get("files") or []
                if res.get("ok"):
                    rec["status"] = "done"
                    rec["summary"] = str(res.get("summary") or "")
                    rec["error"] = None
                else:
                    rec["status"] = "failed"
                    rec["error"] = str(res.get("error") or "unknown error")
                self._persist(rec)
                self._record_history(rec)


def _check_auth(headers: Any, key_file: Path | None) -> bool:
    if key_file is None:
        return True
    try:
        expected = "Bearer " + key_file.read_text(encoding="utf-8").strip()
    except OSError:
        return False
    supplied = headers.get("Authorization", "")
    return bool(supplied) and hmac.compare_digest(supplied, expected)


def make_server(host: str, port: int, store: DushichJobStore,
                key_file: Path | None = DEFAULT_KEY_FILE) -> ThreadingHTTPServer:
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            pass

        def _send_json(self, code: int, payload: dict[str, Any]) -> None:
            body = json.dumps(payload).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def do_GET(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path == "/health":
                self._send_json(200, {"status": "ok", "service": "dushich_helper", **store.stats()})
                return
            if not _check_auth(self.headers, key_file):
                self._send_json(401, {"ok": False, "error": "unauthorized"})
                return
            qs = parse_qs(parsed.query)
            if parsed.path == "/jobs":
                noob = (qs.get("noob") or [None])[0]
                limit = int((qs.get("limit") or ["10"])[0])
                self._send_json(200, {"ok": True, "jobs": store.list_jobs(noob=noob, limit=limit)})
                return
            m = re.match(r"^/jobs/([a-f0-9]{12})$", parsed.path)
            if m:
                inc = (qs.get("include_code") or ["0"])[0] in ("1", "true", "yes")
                rec = store.get(m.group(1), include_code=inc)
                if rec is None:
                    self._send_json(404, {"ok": False, "error": "job not found"})
                else:
                    self._send_json(200, {"ok": True, **rec})
                return
            self._send_json(404, {"ok": False, "error": "not found"})

        def do_POST(self) -> None:
            parsed = urlparse(self.path)
            if parsed.path != "/jobs":
                self._send_json(404, {"ok": False, "error": "not found"})
                return
            if not _check_auth(self.headers, key_file):
                self._send_json(401, {"ok": False, "error": "unauthorized"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
                if length <= 0 or length > 32768:
                    raise ValueError("Invalid Content-Length")
                body = json.loads(self.rfile.read(length).decode("utf-8"))
                if not isinstance(body, dict):
                    raise ValueError("JSON object required")
                rec = store.submit(
                    noob=body.get("noob", ""),
                    task=body.get("task", ""),
                    context=body.get("context", ""),
                    kind=body.get("kind", "script"),
                )
                self._send_json(202, {
                    "ok": True,
                    "job_id": rec["job_id"],
                    "kind": rec["kind"],
                    "status": rec["status"],
                    "workdir": rec["workdir"],
                })
            except ValueError as exc:
                self._send_json(400, {"ok": False, "error": str(exc)})
            except Exception as exc:
                self._send_json(500, {"ok": False, "error": str(exc)})

    server = ThreadingHTTPServer((host, port), Handler)
    server.daemon_threads = True
    return server


def main() -> int:
    ap = argparse.ArgumentParser(description="Noobia Dushich Helper Service (port 5055)")
    ap.add_argument("--host", default="0.0.0.0")
    ap.add_argument("--port", type=int, default=DEFAULT_PORT)
    ap.add_argument("--work-root", default=str(DEFAULT_WORK_ROOT))
    ap.add_argument("--key-file", default=str(DEFAULT_KEY_FILE))
    ap.add_argument("--codex-bin", default=DEFAULT_CODEX_BIN, help="Optional on-device codex binary (e.g. /usr/local/libexec/lynx/codex)")
    ap.add_argument("--coder-user", default=DEFAULT_CODER_USER, help="Optional Unix user for on-device codex (e.g. lynx-coder)")
    ap.add_argument("--model", default=DEFAULT_CODEX_MODEL, help="Model name for on-device codex")
    args = ap.parse_args()

    def _bound_runner(noob, job_id, task, ctx, workdir, timeout_s, kind="script", history_context=""):
        return default_runner(
            noob, job_id, task, ctx, workdir, timeout_s,
            kind=kind, history_context=history_context,
            codex_bin=args.codex_bin, coder_user=args.coder_user, codex_model=args.model,
        )

    store = DushichJobStore(work_root=Path(args.work_root), runner=_bound_runner)
    key_path = None if os.environ.get("DUSHICH_HELPER_NO_AUTH") == "1" else Path(args.key_file)
    server = make_server(args.host, args.port, store, key_file=key_path)
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        server.server_close()
        store.close()
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
