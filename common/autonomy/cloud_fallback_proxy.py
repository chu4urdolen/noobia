#!/usr/bin/env python3
"""Common Responses-API 5-tier cloud-fallback proxy for Codex/CLI Autonomous Noobs (e.g. Argus).

Runs locally on the Noob's own machine (127.0.0.1:8081) so it works even when Nexus is
unreachable. Implements the exact same common Autonomous Noob fallback path as
common/autonomy/agent/ (CLOUD-FALLBACK.md):
  1. Nexus local GPU first (with bounded GPU ticket wait before spillover)
  2. Ordered cloud providers (Groq -> OpenRouter -> OpenAI -> DeepSeek) gated by
     allow_cloud_fallback (default False), consulting the shared Nexus token-counter
     server (Nexus:5057) with local cloud_usage.json fallback when Nexus is offline.
  3. Live failover on HTTP 4xx/5xx/timeout across cloud providers, plus loud
     cloud_fallback_fired and cloud_usage audit logging.

No secrets are stored in config files; keys are read from private 0600 key files.
"""

from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import time
from typing import Any
import urllib.error
import urllib.request

MAX_BODY = 16 * 1024 * 1024


def read_key(path: str | None) -> str:
    if not path:
        return ""
    key = Path(path).read_text(encoding="utf-8").strip()
    if not key or len(key) > 512 or "\n" in key or "\r" in key:
        raise RuntimeError("Invalid inference credential")
    return key


def _utc_windows(now: float | None = None) -> tuple[str, str, str]:
    gm = time.gmtime(time.time() if now is None else now)
    return (
        time.strftime("%Y-%m-%d", gm),
        time.strftime("%Y-%m-%dT%H", gm),
        time.strftime("%Y-%m-%dT%H:%M", gm),
    )


class FallbackRouter:
    def __init__(self, cfg: dict[str, Any]):
        self.cfg = cfg
        self.noob = str(cfg.get("name") or "noob")
        self.allow_cloud = bool(cfg.get("allow_cloud_fallback", False))
        self.nexus = cfg.get("nexus") or {}
        self.cloud_providers = list(cfg.get("cloud_brain") or [])
        self.token_counter_url = cfg.get("token_counter_url") or ""
        self.gpu_ticket_timeout_s = float(cfg.get("gpu_ticket_timeout_s", 25.0))
        self.cloud_timeout_s = float(cfg.get("cloud_timeout_s", 45.0))
        self.usage_file = Path(cfg.get("cloud_usage_file") or Path.home() / ".local/state/noobia/cloud_usage.json")
        self.audit_file = Path(cfg.get("audit_file") or Path.home() / ".local/state/noobia/cloud_proxy_audit.jsonl")

    def audit(self, event: dict[str, Any]) -> None:
        try:
            self.audit_file.parent.mkdir(parents=True, exist_ok=True)
            row = {"time": time.time(), **event}
            with self.audit_file.open("a", encoding="utf-8") as f:
                f.write(json.dumps(row, ensure_ascii=True) + "\n")
        except OSError:
            pass

    def _remote_counter(self, endpoint: str, payload: dict[str, Any]) -> dict[str, Any] | None:
        if not self.token_counter_url:
            return None
        req = urllib.request.Request(
            self.token_counter_url.rstrip("/") + endpoint,
            data=json.dumps(payload, ensure_ascii=True).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "NoobAgent/1"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=1.5) as resp:
                if resp.status == 200:
                    data = json.load(resp)
                    return data if isinstance(data, dict) else None
        except Exception:
            return None
        return None

    def _read_local_usage(self, now: float | None = None) -> dict[str, Any]:
        day, hour, minute = _utc_windows(now)
        try:
            data = json.loads(self.usage_file.read_text(encoding="utf-8"))
            if isinstance(data, dict) and data.get("date") == day:
                bp = {}
                for k, v in (data.get("by_provider") or {}).items():
                    if not isinstance(v, dict):
                        continue
                    same_hr = v.get("hour") == hour
                    same_min = v.get("minute") == minute
                    bp[str(k)] = {
                        "tokens": max(0, int(v.get("tokens", 0))),
                        "calls": max(0, int(v.get("calls", 0))),
                        "hour": hour,
                        "hour_tokens": max(0, int(v.get("hour_tokens", 0))) if same_hr else 0,
                        "hour_calls": max(0, int(v.get("hour_calls", 0))) if same_hr else 0,
                        "minute": minute,
                        "minute_calls": max(0, int(v.get("minute_calls", 0))) if same_min else 0,
                    }
                return {"date": day, "tokens": max(0, int(data.get("tokens", 0))),
                        "calls": max(0, int(data.get("calls", 0))), "by_provider": bp}
        except (OSError, ValueError, TypeError):
            pass
        return {"date": day, "tokens": 0, "calls": 0, "by_provider": {}}

    def record_usage(self, provider: str, model: str, usage: dict[str, Any]) -> None:
        in_tok = max(0, int(usage.get("input_tokens", 0) or 0))
        out_tok = max(0, int(usage.get("output_tokens", 0) or 0))
        total = usage.get("total_tokens")
        delta = max(0, int(total)) if isinstance(total, int) else (in_tok + out_tok)
        day, hour, minute = _utc_windows()
        state = self._read_local_usage()
        state["tokens"] += delta
        state["calls"] += 1
        bp = state.setdefault("by_provider", {})
        cur = bp.get(provider) or {"tokens": 0, "calls": 0, "hour": hour, "hour_tokens": 0,
                                   "hour_calls": 0, "minute": minute, "minute_calls": 0}
        bp[provider] = {
            "tokens": int(cur.get("tokens", 0)) + delta,
            "calls": int(cur.get("calls", 0)) + 1,
            "hour": hour,
            "hour_tokens": int(cur.get("hour_tokens", 0)) + delta,
            "hour_calls": int(cur.get("hour_calls", 0)) + 1,
            "minute": minute,
            "minute_calls": int(cur.get("minute_calls", 0)) + 1,
        }
        try:
            self.usage_file.parent.mkdir(parents=True, exist_ok=True)
            tmp = self.usage_file.with_suffix(".tmp")
            fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
            with os.fdopen(fd, "w", encoding="utf-8") as f:
                json.dump(state, f, ensure_ascii=True)
            os.replace(tmp, self.usage_file)
        except OSError:
            pass
        self._remote_counter("/v1/record", {
            "provider": provider, "noob": self.noob, "model": model,
            "input_tokens": in_tok, "output_tokens": out_tok, "total_tokens": delta,
        })
        self.audit({"event": "cloud_usage", "provider": provider, "model": model,
                    "input_tokens": in_tok, "output_tokens": out_tok, "total_tokens": delta,
                    "utc_day": day})

    def budget_ok(self, prov: dict[str, Any]) -> bool:
        name = str(prov.get("name") or "cloud")
        d_tok = int(prov.get("daily_token_limit", 0) or 0)
        h_tok = int(prov.get("hourly_token_limit", 0) or 0)
        d_req = int(prov.get("daily_request_limit", 0) or 0)
        h_req = int(prov.get("hourly_request_limit", 0) or 0)
        m_req = int(prov.get("minute_request_limit", 0) or 0)
        if d_tok <= 0 and h_tok <= 0 and d_req <= 0 and h_req <= 0 and m_req <= 0:
            return True
        remote = self._remote_counter("/v1/check", {
            "provider": name, "noob": self.noob,
            "daily_token_limit": d_tok, "hourly_token_limit": h_tok,
            "daily_request_limit": d_req, "hourly_request_limit": h_req,
            "minute_request_limit": m_req,
        })
        if remote is not None and "allowed" in remote:
            return bool(remote["allowed"])
        entry = (self._read_local_usage().get("by_provider") or {}).get(name, {})
        if d_tok > 0 and int(entry.get("tokens", 0)) >= d_tok:
            return False
        if h_tok > 0 and int(entry.get("hour_tokens", 0)) >= h_tok:
            return False
        if d_req > 0 and int(entry.get("calls", 0)) >= d_req:
            return False
        if h_req > 0 and int(entry.get("hour_calls", 0)) >= h_req:
            return False
        if m_req > 0 and int(entry.get("minute_calls", 0)) >= m_req:
            return False
        return True

    def try_nexus_ticket(self) -> tuple[str | None, str]:
        base = str(self.nexus.get("base_url") or "").rstrip("/")
        if not base:
            return None, "unreachable"
        root = base[:-3] if base.endswith("/v1") else base
        key = read_key(self.nexus.get("key_path")) if self.nexus.get("key_path") else str(self.nexus.get("key") or "")
        headers = {"Content-Type": "application/json", "User-Agent": "NoobAgent/1"}
        if key:
            headers["Authorization"] = "Bearer " + key
        req = urllib.request.Request(
            root + "/gpu/ticket",
            data=json.dumps({"priority": "high", "ttl_s": 30}).encode("utf-8"),
            headers=headers, method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=self.gpu_ticket_timeout_s) as resp:
                if resp.status == 200:
                    tid = json.load(resp).get("ticket")
                    if isinstance(tid, str) and tid:
                        return tid, "ok"
        except TimeoutError:
            return None, "timeout"
        except urllib.error.URLError as exc:
            if isinstance(getattr(exc, "reason", None), TimeoutError):
                return None, "timeout"
            return None, "unreachable"
        except Exception:
            return None, "unreachable"
        return None, "unreachable"

    def release_nexus_ticket(self, ticket: str | None) -> None:
        if not ticket:
            return
        base = str(self.nexus.get("base_url") or "").rstrip("/")
        if not base:
            return
        root = base[:-3] if base.endswith("/v1") else base
        try:
            key = read_key(self.nexus.get("key_path")) if self.nexus.get("key_path") else str(self.nexus.get("key") or "")
        except (OSError, RuntimeError):
            key = ""
        headers = {"Authorization": "Bearer " + key} if key else {}
        req = urllib.request.Request(f"{root}/gpu/ticket/{ticket}", headers=headers, method="DELETE")
        try:
            with urllib.request.urlopen(req, timeout=3):
                pass
        except Exception:
            pass

    def eligible_clouds(self, want_provider: str = "") -> list[dict[str, Any]]:
        if not self.allow_cloud:
            return []
        clouds = list(self.cloud_providers)
        if want_provider:
            clouds = ([c for c in clouds if c.get("name") == want_provider]
                      + [c for c in clouds if c.get("name") != want_provider])
        out = []
        for c in clouds:
            if not self.budget_ok(c):
                continue
            try:
                key = read_key(c.get("key_path"))
            except (OSError, RuntimeError):
                continue
            if key:
                out.append({**c, "_key": key})
        return out


def _extract_usage_from_bytes(raw: bytes) -> dict[str, Any] | None:
    text = raw.decode("utf-8", "replace")
    # Non-streaming JSON response
    stripped = text.strip()
    if stripped.startswith("{"):
        try:
            obj = json.loads(stripped)
            if isinstance(obj, dict) and isinstance(obj.get("usage"), dict):
                return obj["usage"]
        except ValueError:
            pass
    # SSE stream: scan for response.completed event with usage
    for line in reversed(text.splitlines()):
        if not line.startswith("data:"):
            continue
        chunk = line[5:].strip()
        if not chunk or chunk == "[DONE]":
            continue
        try:
            ev = json.loads(chunk)
        except ValueError:
            continue
        if isinstance(ev, dict):
            resp = ev.get("response") if isinstance(ev.get("response"), dict) else ev
            if isinstance(resp.get("usage"), dict):
                return resp["usage"]
    return None


def make_handler(router: FallbackRouter):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def _send_json(self, code: int, obj: dict[str, Any]) -> None:
            raw = json.dumps(obj, ensure_ascii=True).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                self._send_json(200, {"ok": True, "service": "noobia-cloud-fallback-proxy",
                                      "noob": router.noob, "allow_cloud_fallback": router.allow_cloud})
            elif self.path.rstrip("/") == "/v1/models":
                m = str(router.nexus.get("model") or "qwen3.8-27b")
                self._send_json(200, {"object": "list", "data": [{"id": m, "object": "model", "owned_by": "noobia"}]})
            else:
                self._send_json(404, {"error": "not found"})

        def _forward_stream(self, url: str, headers: dict[str, str], body: bytes, timeout: float) -> tuple[int, str, bytes]:
            req = urllib.request.Request(url, data=body, headers=headers, method="POST")
            with urllib.request.urlopen(req, timeout=timeout) as resp:
                ctype = resp.headers.get("Content-Type", "application/json")
                self.send_response(resp.status)
                self.send_header("Content-Type", ctype)
                self.end_headers()
                collected = bytearray()
                while True:
                    chunk = resp.read(4096)
                    if not chunk:
                        break
                    self.wfile.write(chunk)
                    self.wfile.flush()
                    if len(collected) < 2 * 1024 * 1024:
                        collected.extend(chunk)
                return resp.status, ctype, bytes(collected)

        def do_POST(self) -> None:  # noqa: N802
            if self.path.rstrip("/") != "/v1/responses":
                self._send_json(404, {"error": "not found"})
                return
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send_json(400, {"error": "invalid content-length"})
                return
            if length <= 0 or length > MAX_BODY:
                self._send_json(413, {"error": "body too large"})
                return
            raw = self.rfile.read(length)
            try:
                payload = json.loads(raw.decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                self._send_json(400, {"error": "invalid json"})
                return

            force_cloud = self.headers.get("X-Noobia-Cloud-Provider", "").strip()
            reason = "nexus_unavailable"

            # 1. Try Nexus first unless explicitly forcing a cloud provider for testing
            if not force_cloud:
                ticket, status = router.try_nexus_ticket()
                if status == "ok":
                    nbase = str(router.nexus.get("base_url") or "").rstrip("/")
                    nkey = read_key(router.nexus.get("key_path")) if router.nexus.get("key_path") else str(router.nexus.get("key") or "")
                    hdrs = {"Content-Type": "application/json", "User-Agent": "NoobAgent/1"}
                    if nkey:
                        hdrs["Authorization"] = "Bearer " + nkey
                    if ticket:
                        hdrs["X-Noobia-Ticket"] = ticket
                    try:
                        self._forward_stream(nbase + "/responses", hdrs, raw, timeout=900.0)
                        return
                    except Exception as exc:
                        router.audit({"event": "nexus_failed", "error": str(exc)[:200]})
                        reason = "nexus_error"
                    finally:
                        router.release_nexus_ticket(ticket)
                else:
                    reason = "gpu_ticket_timeout" if status == "timeout" else "nexus_unavailable"

            # 2. Cloud fallback chain (Groq -> OpenRouter -> OpenAI -> DeepSeek)
            clouds = router.eligible_clouds(want_provider=force_cloud)
            last_err = "All inference backends unavailable"
            for prov in clouds:
                pname = str(prov.get("name") or "cloud")
                pmodel = str(prov.get("model") or "")
                pbase = str(prov.get("base_url") or "").rstrip("/")
                cpayload = dict(payload)
                if pmodel:
                    cpayload["model"] = pmodel
                cpayload.pop("reasoning", None)
                if isinstance(cpayload.get("tools"), list):
                    cpayload["tools"] = [
                        ({**t, "strict": False} if isinstance(t, dict) and t.get("type") == "function" else t)
                        for t in cpayload["tools"]
                    ]
                cbytes = json.dumps(cpayload, ensure_ascii=True).encode("utf-8")
                hdrs = {
                    "Authorization": "Bearer " + prov["_key"],
                    "Content-Type": "application/json",
                    "User-Agent": "NoobAgent/1",
                }
                try:
                    _, _, data = self._forward_stream(pbase + "/responses", hdrs, cbytes, timeout=router.cloud_timeout_s)
                    router.audit({"event": "cloud_fallback_fired", "provider": pname, "model": pmodel, "reason": force_cloud or reason})
                    usage = _extract_usage_from_bytes(data)
                    if usage:
                        router.record_usage(pname, pmodel, usage)
                    return
                except urllib.error.HTTPError as exc:
                    last_err = f"{pname} HTTP {exc.code}"
                    router.audit({"event": "cloud_provider_failed", "provider": pname, "model": pmodel, "error": last_err})
                except Exception as exc:
                    last_err = f"{pname} {type(exc).__name__}"
                    router.audit({"event": "cloud_provider_failed", "provider": pname, "model": pmodel, "error": last_err})
            self._send_json(503, {"error": last_err})

    return Handler


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Common 5-tier cloud-fallback Responses proxy for CLI Noobs")
    parser.add_argument("--config", type=Path, required=True)
    parser.add_argument("--host", default="127.0.0.1")
    parser.add_argument("--port", type=int, default=8081)
    args = parser.parse_args(argv)
    cfg = json.loads(args.config.read_text(encoding="utf-8"))
    router = FallbackRouter(cfg)
    srv = ThreadingHTTPServer((args.host, args.port), make_handler(router))
    print(f"noobia-cloud-fallback-proxy listening on {args.host}:{args.port} noob={router.noob}", flush=True)
    srv.serve_forever()


if __name__ == "__main__":
    main()
