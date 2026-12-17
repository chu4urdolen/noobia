#!/usr/bin/env python3
"""Plug-and-play Dushich coding helper client for ANY autonomous Noob.

Resolves Nexus's Dushich helper service purely from the Noob's `noob.json`
(`Noob.load().url("dushich")`, falling back to `noob.resolve("Nexus:5055")` /
contact book) and authenticates with `Noob.load().key("dushich") or Noob.load().key("brain")`.
Zero hardcoded IPs, zero per-Noob boilerplate.

Capabilities:
- `submit_code_task(task, context="", kind="script|tool|service", watch=True)`
- `get_job_status(job_id, include_code=False)`
- `list_jobs(limit=5)`
- `install_tool_from_job(job_id, filename=None, target_dir=...)`: validates a
  `# NOOBIA_TOOL:` drop-in script written by Dushich (name regex, JSON header,
  syntax compile, Principle-10/safety guard) and installs it atomically into
  `/var/lib/noobia/tools/` so `ToolRegistry` discovers it on the very next turn.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time
from typing import Any
import urllib.error
import urllib.request

HERE = Path(__file__).resolve().parent
for _p in (str(HERE), "/usr/local/lib/noobia/autonomy"):
    if _p not in sys.path:
        sys.path.insert(0, _p)

DROPIN_DIR = Path(os.environ.get("NOOBIA_TOOLS_DIR", "/var/lib/noobia/tools"))
WATCH_TIMEOUT_S = float(os.environ.get("NOOBIA_DUSHICH_WATCH_TIMEOUT_S", "4000"))
_SYSLOG_VIEWS = frozenset({"/var/log/messages", "/var/log/syslog"})
TOOL_NAME_RE = re.compile(r"^[a-z][a-z0-9_]{0,63}$")
TOOL_HEADER_RE = re.compile(r"^#\s*NOOBIA_TOOL:\s*(\{.*\})\s*$")
FORBIDDEN_SNIPPETS = (
    "reboot", "poweroff", "shutdown", "rm -rf /", "mkfs", "dd if=",
    "/etc/init.d/", "systemctl ", "rc-service ", "passwd ",
)


def resolve_config() -> tuple[str, str, str | None]:
    """Return (noob_name, base_url, bearer_key) from Noob.load() / contact book."""
    noob_name = os.environ.get("NOOBIA_NOOB_NAME", "")
    base_url = os.environ.get("NOOBIA_DUSHICH_URL", "")
    key = os.environ.get("NOOBIA_DUSHICH_KEY", "") or None

    try:
        from noob import Noob  # type: ignore
        n = Noob.load()
        if not noob_name:
            noob_name = str(n.name or "noob").lower()
        if not base_url:
            base_url = n.url("dushich") or ""
        if not key:
            key = n.key("dushich") or n.key("brain")
    except Exception:
        pass

    if not base_url:
        # Prefer a local same-machine dushich_helper (same OS/hardware/env as the Noob's tools)
        try:
            with urllib.request.urlopen("http://127.0.0.1:5055/health", timeout=0.6) as resp:
                if resp.status == 200:
                    base_url = "http://127.0.0.1:5055"
        except Exception:
            pass
    if not base_url:
        try:
            from noob import resolve  # type: ignore
            base_url = resolve("Nexus:112/dushich") or ""
        except Exception:
            pass
    if not base_url:
        try:
            import contacts  # type: ignore
            nx = contacts.get("Nexus") or {}
            addr = nx.get("address") or nx.get("ip")
            if addr:
                base_url = f"http://{addr}:112/dushich"
        except Exception:
            pass

    if not noob_name:
        noob_name = os.uname().nodename.lower().split(".")[0] or "noob"
    return noob_name, base_url.rstrip("/"), key


def _http_json(url: str, *, method: str = "GET", payload: dict[str, Any] | None = None,
               key: str | None = None, timeout: float = 10.0) -> dict[str, Any]:
    headers = {"Accept": "application/json"}
    if key:
        headers["Authorization"] = f"Bearer {key}"
    data = None
    if payload is not None:
        data = json.dumps(payload).encode("utf-8")
        headers["Content-Type"] = "application/json"
    req = urllib.request.Request(url, data=data, headers=headers, method=method)
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            return json.loads(resp.read().decode("utf-8", errors="replace"))
    except urllib.error.HTTPError as exc:
        body = exc.read().decode("utf-8", errors="replace")[:300]
        return {"ok": False, "error": f"HTTP {exc.code}: {body}"}
    except (OSError, ValueError) as exc:
        return {"ok": False, "error": f"Dushich helper unreachable: {exc}"}


def _resolve_senses_view() -> tuple[Path | None, bool]:
    """Return (file_view_path, explicit) if this Noob uses a file-backed senses view."""
    env_view = os.environ.get("NOOBIA_SENSES_VIEW", "").strip()
    if env_view:
        return Path(env_view), True
    try:
        from noob import Noob  # type: ignore
        view = str((Noob.load().config.get("logs") or {}).get("view") or "").strip()
        if view and view not in _SYSLOG_VIEWS:
            return Path(view), False
    except Exception:
        pass
    return None, False


def emit_coding_done(job_id: str, status: str, summary: str, files: list[str],
                     kind: str = "script", timing: dict[str, Any] | None = None,
                     view_path: Path | None = None) -> None:
    clean_sum = " ".join((summary or "").split())[:380]
    files_s = f" Files: {', '.join(files[:5])}." if files else ""
    t_str = f" ({timing.get('run_s')}s)" if isinstance(timing, dict) and timing.get("run_s") is not None else ""
    text = f"Dushich finished your {kind} task ({job_id}, {status}{t_str}): {clean_sum}{files_s}".strip()
    line = f"NOOBIA P35 dushich coding.done job_id={job_id} kind={kind} status={status} | {text}"
    sink_mode = "syslog"
    try:
        import viewlog
        sink_mode = viewlog.sink()
        viewlog.write("noobia-sense", line)
    except Exception:
        pass
    target, explicit = (Path(view_path), True) if view_path is not None else _resolve_senses_view()
    if target is not None and (explicit or sink_mode != "null"):
        try:
            target.parent.mkdir(parents=True, exist_ok=True)
            with target.open("a", encoding="utf-8") as fh:
                fh.write("noobia-sense: " + line + "\n")
        except OSError:
            pass


def submit_code_task(task: str, context: str = "", *, kind: str = "script",
                     watch: bool = True) -> dict[str, Any]:
    noob_name, base_url, key = resolve_config()
    if not base_url:
        return {"ok": False, "error": "Dushich helper URL could not be resolved from noob.json or contact book."}
    res = _http_json(
        f"{base_url}/jobs",
        method="POST",
        payload={"noob": noob_name, "task": task, "context": context, "kind": kind},
        key=key,
        timeout=10.0,
    )
    if res.get("ok") and watch and res.get("job_id"):
        _spawn_watcher(res["job_id"])
    return res


def get_job_status(job_id: str, *, include_code: bool = False) -> dict[str, Any]:
    _, base_url, key = resolve_config()
    if not base_url:
        return {"ok": False, "error": "Dushich helper URL could not be resolved."}
    q = "?include_code=1" if include_code else ""
    return _http_json(f"{base_url}/jobs/{job_id}{q}", method="GET", key=key, timeout=10.0)


def list_jobs(limit: int = 5) -> dict[str, Any]:
    noob_name, base_url, key = resolve_config()
    if not base_url:
        return {"ok": False, "error": "Dushich helper URL could not be resolved."}
    return _http_json(f"{base_url}/jobs?noob={noob_name}&limit={int(limit)}", method="GET", key=key, timeout=10.0)


def _validate_dropin_tool(filename: str, content: str) -> tuple[bool, str]:
    p = Path(filename)
    if p.name != filename or p.suffix not in (".py", ".sh"):
        return False, f"Invalid tool filename {filename!r} (must be flat .py or .sh)"
    if not TOOL_NAME_RE.match(p.stem):
        return False, f"Invalid tool name {p.stem!r}"
    low = content.lower()
    for bad in FORBIDDEN_SNIPPETS:
        if bad in low:
            return False, f"Refusing tool containing restricted command {bad!r} (needs install packet)"
    header_ok = False
    for line in content.splitlines()[:25]:
        m = TOOL_HEADER_RE.match(line.strip())
        if m:
            try:
                meta = json.loads(m.group(1))
                if isinstance(meta, dict) and isinstance(meta.get("description"), str) and meta["description"].strip():
                    header_ok = True
                    break
            except ValueError:
                return False, "Malformed JSON in # NOOBIA_TOOL header"
    if not header_ok:
        return False, "Missing valid # NOOBIA_TOOL: {...} header in first 25 lines"
    if p.suffix == ".py":
        try:
            compile(content, filename, "exec")
        except SyntaxError as exc:
            return False, f"Python syntax error: {exc}"
    return True, "ok"


def install_tool_from_job(job_id: str, filename: str | None = None,
                          target_dir: Path | None = None) -> dict[str, Any]:
    """Fetch a validated `# NOOBIA_TOOL:` script from a finished Dushich job into `/var/lib/noobia/tools/`."""
    res = get_job_status(job_id, include_code=True)
    if not res.get("ok"):
        return res
    if res.get("status") != "done":
        return {"ok": False, "error": f"Job {job_id} is not done (status={res.get('status')})."}
    code_map: dict[str, str] = res.get("code") or {}
    if not code_map:
        return {"ok": False, "error": f"No files returned for job {job_id}."}

    chosen = filename
    if not chosen:
        for rel, body in code_map.items():
            ok, _ = _validate_dropin_tool(Path(rel).name, body)
            if ok:
                chosen = rel
                break
    if not chosen or chosen not in code_map:
        return {"ok": False, "error": f"No valid # NOOBIA_TOOL file found in job {job_id} (files={list(code_map.keys())})."}

    fname = Path(chosen).name
    content = code_map[chosen]
    ok, reason = _validate_dropin_tool(fname, content)
    if not ok:
        return {"ok": False, "error": reason}

    dest_dir = Path(target_dir) if target_dir is not None else DROPIN_DIR
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest = dest_dir / fname
    tmp = dest.with_suffix(dest.suffix + ".tmp")
    tmp.write_text(content, encoding="utf-8")
    os.chmod(tmp, 0o755)
    os.replace(tmp, dest)
    return {
        "ok": True,
        "installed": str(dest),
        "tool_name": Path(fname).stem,
        "note": f"Tool '{Path(fname).stem}' is now live in {dest_dir} and will be available on your very next turn!",
    }


def _spawn_watcher(job_id: str) -> None:
    """Fork a detached background watcher so the Noob hears Dushich's result automatically."""
    try:
        subprocess.Popen(
            [sys.executable, str(Path(__file__).resolve()), "--watch", job_id],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            start_new_session=True,
            close_fds=True,
        )
    except OSError:
        pass


def _watch_loop(job_id: str, max_wait_s: float = WATCH_TIMEOUT_S, poll_s: float = 5.0) -> int:
    deadline = time.monotonic() + max_wait_s
    while time.monotonic() < deadline:
        time.sleep(poll_s)
        res = get_job_status(job_id)
        if not res.get("ok"):
            continue
        status = res.get("status")
        if status in ("done", "failed"):
            summary = res.get("summary") or res.get("error") or status
            emit_coding_done(
                job_id, status, summary, res.get("files") or [],
                kind=str(res.get("kind") or "script"),
                timing=res.get("timing"),
            )
            return 0
    emit_coding_done(job_id, "timeout", "Still running on Nexus; use ask_dushich(action='status') to check later.", [])
    return 0


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--watch":
        return _watch_loop(sys.argv[2])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
