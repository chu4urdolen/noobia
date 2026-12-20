#!/usr/bin/env python3
"""Shared Nexus cloud token-counter server for all Autonomous Noobs.

Tracks per-provider UTC-day, UTC-hour, and UTC-minute token and request counts
across every Noob (Lynx, Iris, Rose, Argus, ...) that shares Noobia's cloud
fallback accounts (Groq, OpenRouter, OpenAI, DeepSeek).

Endpoints:
  GET  /health      -> {"ok": true, "service": "noobia-token-counter"}
  GET  /v1/usage    -> current UTC-day/hour/minute usage across all providers
  POST /v1/check    -> check provider limits; returns {"allowed": bool, "reason": str, "usage": dict}
  POST /v1/record   -> record one cloud call's tokens/request; returns {"ok": true, "usage": dict}

No secrets are stored or handled here; state is written atomically (0600).
"""

from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import threading
import time
from typing import Any

DEFAULT_HOST = "0.0.0.0"
DEFAULT_PORT = 5057
DEFAULT_STATE = Path(os.environ.get(
    "NOOBIA_TOKEN_COUNTER_STATE",
    str(Path.home() / ".local" / "state" / "noobia" / "token_counter.json"),
))
MAX_BODY = 16384


def _utc_windows(now: float | None = None) -> tuple[str, str, str]:
    gm = time.gmtime(time.time() if now is None else now)
    return (
        time.strftime("%Y-%m-%d", gm),
        time.strftime("%Y-%m-%dT%H", gm),
        time.strftime("%Y-%m-%dT%H:%M", gm),
    )


class TokenCounterStore:
    """Thread-safe, atomic-persisted per-provider UTC day/hour/minute counter."""

    def __init__(self, state_path: Path = DEFAULT_STATE):
        self.state_path = Path(state_path)
        self._lock = threading.Lock()
        self._data: dict[str, Any] = self._load()

    def _empty(self, day: str, history: dict[str, Any] | None = None) -> dict[str, Any]:
        return {"date": day, "tokens": 0, "calls": 0, "by_provider": {}, "by_noob": {},
                "history": dict(history or {})}

    def _load(self) -> dict[str, Any]:
        day, _, _ = _utc_windows()
        try:
            raw = json.loads(self.state_path.read_text(encoding="utf-8"))
            if isinstance(raw, dict):
                hist = raw.get("history") if isinstance(raw.get("history"), dict) else {}
                if raw.get("date") == day:
                    raw.setdefault("by_provider", {})
                    raw.setdefault("by_noob", {})
                    raw["history"] = hist
                    self._sync_today_history_locked(raw)
                    return raw
                # Preserve previous day into history on rollover
                prev_day = raw.get("date")
                if isinstance(prev_day, str) and len(prev_day) == 10 and int(raw.get("calls", 0) or 0) > 0:
                    hist[prev_day] = self._day_summary(raw)
                return self._empty(day, history=self._trim_history(hist, day))
        except (OSError, ValueError, TypeError):
            pass
        return self._empty(day)

    @staticmethod
    def _day_summary(data: dict[str, Any]) -> dict[str, Any]:
        bp = {
            str(k): {"tokens": int(v.get("tokens", 0)), "calls": int(v.get("calls", 0))}
            for k, v in (data.get("by_provider") or {}).items() if isinstance(v, dict)
        }
        bn = {
            str(k): {"tokens": int(v.get("tokens", 0)), "calls": int(v.get("calls", 0))}
            for k, v in (data.get("by_noob") or {}).items() if isinstance(v, dict)
        }
        return {"tokens": int(data.get("tokens", 0)), "calls": int(data.get("calls", 0)),
                "by_provider": bp, "by_noob": bn}

    @staticmethod
    def _trim_history(hist: dict[str, Any], today: str, keep_days: int = 30) -> dict[str, Any]:
        keys = sorted(k for k in hist if isinstance(k, str) and len(k) == 10)
        if len(keys) > keep_days:
            keys = keys[-keep_days:]
        return {k: hist[k] for k in keys}

    def _sync_today_history_locked(self, data: dict[str, Any]) -> None:
        day = data.get("date")
        if isinstance(day, str) and len(day) == 10:
            hist = data.setdefault("history", {})
            hist[day] = self._day_summary(data)
            data["history"] = self._trim_history(hist, day)

    def _history_series_locked(self, now: float | None = None, days: int = 30) -> list[dict[str, Any]]:
        ts = time.time() if now is None else now
        hist = self._data.get("history") or {}
        out = []
        for offset in range(days - 1, -1, -1):
            d = time.strftime("%Y-%m-%d", time.gmtime(ts - offset * 86400))
            entry = hist.get(d) if isinstance(hist.get(d), dict) else None
            if entry:
                out.append({"date": d, "tokens": int(entry.get("tokens", 0)),
                            "calls": int(entry.get("calls", 0)),
                            "by_provider": entry.get("by_provider") or {},
                            "by_noob": entry.get("by_noob") or {}})
            else:
                out.append({"date": d, "tokens": 0, "calls": 0, "by_provider": {}, "by_noob": {}})
        return out

    def _save_locked(self) -> None:
        self.state_path.parent.mkdir(parents=True, exist_ok=True)
        tmp = self.state_path.with_suffix(".tmp")
        fd = os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as f:
            json.dump(self._data, f, ensure_ascii=True, indent=2)
        os.replace(tmp, self.state_path)

    def _normalize_locked(self, now: float | None = None) -> tuple[str, str, str]:
        day, hour, minute = _utc_windows(now)
        if self._data.get("date") != day:
            hist = self._data.get("history") if isinstance(self._data.get("history"), dict) else {}
            prev_day = self._data.get("date")
            if isinstance(prev_day, str) and len(prev_day) == 10 and int(self._data.get("calls", 0) or 0) > 0:
                hist[prev_day] = self._day_summary(self._data)
            self._data = self._empty(day, history=self._trim_history(hist, day))
        for pdata in self._data.get("by_provider", {}).values():
            if not isinstance(pdata, dict):
                continue
            if pdata.get("hour") != hour:
                pdata["hour"] = hour
                pdata["hour_tokens"] = 0
                pdata["hour_calls"] = 0
            if pdata.get("minute") != minute:
                pdata["minute"] = minute
                pdata["minute_tokens"] = 0
                pdata["minute_calls"] = 0
        return day, hour, minute

    def snapshot(self, now: float | None = None, days: int = 30) -> dict[str, Any]:
        with self._lock:
            self._normalize_locked(now)
            self._sync_today_history_locked(self._data)
            snap = json.loads(json.dumps(self._data))
            snap["history_30d"] = self._history_series_locked(now=now, days=days)
            return snap

    def check(
        self,
        provider: str,
        *,
        daily_token_limit: int = 0,
        hourly_token_limit: int = 0,
        daily_request_limit: int = 0,
        hourly_request_limit: int = 0,
        minute_request_limit: int = 0,
        now: float | None = None,
    ) -> dict[str, Any]:
        with self._lock:
            day, hour, minute = self._normalize_locked(now)
            entry = (self._data.get("by_provider") or {}).get(provider) or {
                "tokens": 0, "calls": 0,
                "hour": hour, "hour_tokens": 0, "hour_calls": 0,
                "minute": minute, "minute_tokens": 0, "minute_calls": 0,
            }
            checks = (
                ("daily_token_limit", int(daily_token_limit or 0), int(entry.get("tokens", 0))),
                ("hourly_token_limit", int(hourly_token_limit or 0), int(entry.get("hour_tokens", 0))),
                ("daily_request_limit", int(daily_request_limit or 0), int(entry.get("calls", 0))),
                ("hourly_request_limit", int(hourly_request_limit or 0), int(entry.get("hour_calls", 0))),
                ("minute_request_limit", int(minute_request_limit or 0), int(entry.get("minute_calls", 0))),
            )
            for name, limit, used in checks:
                if limit > 0 and used >= limit:
                    return {"allowed": False, "reason": name, "date": day, "provider": provider,
                            "usage": dict(entry)}
            return {"allowed": True, "reason": "ok", "date": day, "provider": provider,
                    "usage": dict(entry)}

    def record(
        self,
        provider: str,
        *,
        total_tokens: int = 0,
        input_tokens: int = 0,
        output_tokens: int = 0,
        noob: str = "",
        model: str = "",
        now: float | None = None,
    ) -> dict[str, Any]:
        delta = max(0, int(total_tokens or (int(input_tokens or 0) + int(output_tokens or 0))))
        with self._lock:
            day, hour, minute = self._normalize_locked(now)
            self._data["tokens"] = int(self._data.get("tokens", 0)) + delta
            self._data["calls"] = int(self._data.get("calls", 0)) + 1
            bp = self._data.setdefault("by_provider", {})
            cur = bp.get(provider) or {
                "tokens": 0, "calls": 0,
                "hour": hour, "hour_tokens": 0, "hour_calls": 0,
                "minute": minute, "minute_tokens": 0, "minute_calls": 0,
            }
            cur["tokens"] = int(cur.get("tokens", 0)) + delta
            cur["calls"] = int(cur.get("calls", 0)) + 1
            cur["hour"] = hour
            cur["hour_tokens"] = int(cur.get("hour_tokens", 0)) + delta
            cur["hour_calls"] = int(cur.get("hour_calls", 0)) + 1
            cur["minute"] = minute
            cur["minute_tokens"] = int(cur.get("minute_tokens", 0)) + delta
            cur["minute_calls"] = int(cur.get("minute_calls", 0)) + 1
            if model:
                cur["last_model"] = str(model)[:120]
            bp[provider] = cur
            if noob:
                bn = self._data.setdefault("by_noob", {})
                nc = bn.get(noob) or {"tokens": 0, "calls": 0}
                nc["tokens"] = int(nc.get("tokens", 0)) + delta
                nc["calls"] = int(nc.get("calls", 0)) + 1
                bn[noob] = nc
            self._sync_today_history_locked(self._data)
            try:
                self._save_locked()
            except OSError:
                pass
            return {"ok": True, "date": day, "provider": provider, "usage": dict(cur),
                    "total_day_tokens": self._data["tokens"], "total_day_calls": self._data["calls"]}


def make_handler(store: TokenCounterStore):
    class Handler(BaseHTTPRequestHandler):
        def log_message(self, fmt: str, *args: Any) -> None:
            return

        def _send(self, code: int, payload: dict[str, Any]) -> None:
            raw = json.dumps(payload, ensure_ascii=True).encode("utf-8")
            self.send_response(code)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(raw)))
            self.end_headers()
            self.wfile.write(raw)

        def _read_json(self) -> dict[str, Any] | None:
            try:
                length = int(self.headers.get("Content-Length", "0"))
            except ValueError:
                self._send(400, {"error": "invalid content-length"})
                return None
            if length <= 0 or length > MAX_BODY:
                self._send(400, {"error": "invalid body size"})
                return None
            try:
                data = json.loads(self.rfile.read(length).decode("utf-8"))
            except (ValueError, UnicodeDecodeError):
                self._send(400, {"error": "invalid json"})
                return None
            if not isinstance(data, dict):
                self._send(400, {"error": "json object required"})
                return None
            return data

        def do_GET(self) -> None:  # noqa: N802
            if self.path == "/health":
                self._send(200, {"ok": True, "service": "noobia-token-counter"})
            elif self.path == "/v1/usage":
                self._send(200, store.snapshot())
            else:
                self._send(404, {"error": "not found"})

        def do_POST(self) -> None:  # noqa: N802
            body = self._read_json()
            if body is None:
                return
            provider = str(body.get("provider") or "").strip().lower()
            if not provider or len(provider) > 64:
                self._send(400, {"error": "provider required"})
                return
            if self.path == "/v1/check":
                res = store.check(
                    provider,
                    daily_token_limit=int(body.get("daily_token_limit", 0) or 0),
                    hourly_token_limit=int(body.get("hourly_token_limit", 0) or 0),
                    daily_request_limit=int(body.get("daily_request_limit", 0) or 0),
                    hourly_request_limit=int(body.get("hourly_request_limit", 0) or 0),
                    minute_request_limit=int(body.get("minute_request_limit", 0) or 0),
                )
                self._send(200, res)
            elif self.path == "/v1/record":
                res = store.record(
                    provider,
                    total_tokens=int(body.get("total_tokens", 0) or 0),
                    input_tokens=int(body.get("input_tokens", 0) or 0),
                    output_tokens=int(body.get("output_tokens", 0) or 0),
                    noob=str(body.get("noob") or "")[:64],
                    model=str(body.get("model") or "")[:120],
                )
                self._send(200, res)
            else:
                self._send(404, {"error": "not found"})

    return Handler


def main(argv: list[str] | None = None) -> None:
    parser = argparse.ArgumentParser(description="Shared Nexus cloud token-counter server for Autonomous Noobs")
    parser.add_argument("--host", default=DEFAULT_HOST)
    parser.add_argument("--port", type=int, default=DEFAULT_PORT)
    parser.add_argument("--state", type=Path, default=DEFAULT_STATE)
    args = parser.parse_args(argv)
    store = TokenCounterStore(args.state)
    server = ThreadingHTTPServer((args.host, args.port), make_handler(store))
    print(f"noobia-token-counter listening on {args.host}:{args.port} state={args.state}", flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
