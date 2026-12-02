#!/usr/bin/env python3
"""Plug-and-play Dushich coding helper client for ANY autonomous Noob.

Resolves Nexus's Dushich helper service purely from the Noob's `noob.json`
(`Noob.load().url("dushich")`, falling back to `contacts.resolve("Nexus:5055")`)
and authenticates with `Noob.load().key("dushich") or Noob.load().key("brain")`.
Zero hardcoded IPs, zero per-Noob boilerplate.

Submitting a coding task returns immediately with a `job_id` so the Noob frees
the shared RTX 5090 GPU for Dushich, and optionally spawns a lightweight
detached watcher that emits `NOOBIA P15 dushich coding.done` via syslog when
Dushich finishes.
"""

from __future__ import annotations

import json
import os
from pathlib import Path
import subprocess
import sys
import syslog
import time
from typing import Any
import urllib.error
import urllib.request

HERE = Path(__file__).resolve().parent
for _p in (str(HERE), "/usr/local/lib/noobia/autonomy"):
    if _p not in sys.path:
        sys.path.insert(0, _p)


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
        try:
            from noob import resolve  # type: ignore
            base_url = resolve("Nexus:5055") or ""
        except Exception:
            pass
    if not base_url:
        try:
            import contacts  # type: ignore
            nx = contacts.get("Nexus") or {}
            addr = nx.get("address") or nx.get("ip")
            if addr:
                base_url = f"http://{addr}:5055"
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


def emit_coding_done(job_id: str, status: str, summary: str, files: list[str]) -> None:
    clean_sum = " ".join((summary or "").split())[:400]
    files_s = f" Files: {', '.join(files[:5])}." if files else ""
    text = f"Dushich finished your coding task ({job_id}, {status}): {clean_sum}{files_s}".strip()
    line = f"NOOBIA P15 dushich coding.done job_id={job_id} status={status} | {text}"
    try:
        syslog.openlog(ident="noobia-sense", facility=syslog.LOG_USER)
        syslog.syslog(syslog.LOG_NOTICE, line)
    except Exception:
        pass


def submit_code_task(task: str, context: str = "", *, watch: bool = True) -> dict[str, Any]:
    noob_name, base_url, key = resolve_config()
    if not base_url:
        return {"ok": False, "error": "Dushich helper URL could not be resolved from noob.json or contact book."}
    res = _http_json(
        f"{base_url}/jobs",
        method="POST",
        payload={"noob": noob_name, "task": task, "context": context},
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


def _watch_loop(job_id: str, max_wait_s: float = 280.0, poll_s: float = 5.0) -> int:
    deadline = time.monotonic() + max_wait_s
    while time.monotonic() < deadline:
        time.sleep(poll_s)
        res = get_job_status(job_id)
        if not res.get("ok"):
            continue
        status = res.get("status")
        if status in ("done", "failed"):
            summary = res.get("summary") or res.get("error") or status
            emit_coding_done(job_id, status, summary, res.get("files") or [])
            return 0
    emit_coding_done(job_id, "timeout", "Still running on Nexus; use ask_dushich(action='status') to check later.", [])
    return 0


def main() -> int:
    if len(sys.argv) == 3 and sys.argv[1] == "--watch":
        return _watch_loop(sys.argv[2])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
