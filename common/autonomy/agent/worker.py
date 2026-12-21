#!/usr/bin/env python3
"""The common agent worker: one supervised loop that runs a Noob's agent jobs (HARNESS.md H4b).

It claims jobs from the Noob's durable queue (jobqueue.py), runs her agent once
per job (dropping to an unprivileged user when one is set), records her
thought, acknowledges the events the job answered, and delivers her reply to
Aigel, signed with her Aigel key. It waits instead of working when her body
says so (power saving, battery, heat: Principle 10 quiescence) and when her
inference is not reachable (never spending cloud credits because Nexus is busy).

Everything Noob-specific comes from her noob.json:
    paths.jobs, paths.events_db, paths.power_mode, services.aigel, keys.aigel,
    services.brain / cloud_brain + keys (as the agent uses them), and
    agent.worker: {command, stop_file, thought_file, user_env, timeout_s,
                   max_job_retries, retry_delay_s,
                   ready: {command, skip_if, min_battery_percent, max_battery_temp_mC,
                           max_thermal_mC, charging_mA, enough_battery_percent,
                           block_on_issues (default true; false = only the limits count)}}

Grown from Lynx's lynx-agent-worker (LNX-73 privilege drop, spawn recovery,
inference gate, signed replies).
"""

from __future__ import annotations

from dataclasses import dataclass, field
import hashlib
import hmac
import json
import os
from pathlib import Path
import re
import signal
import sqlite3
import subprocess
import sys
import time
import unicodedata
import urllib.error
import urllib.request

HERE = Path(__file__).resolve().parent
for _p in (str(HERE), str(HERE.parent), str(HERE.parent.parent)):
    if _p not in sys.path:
        sys.path.insert(0, _p)

from jobqueue import JobQueue, QueueError  # noqa: E402

PR_SET_NO_NEW_PRIVS = 38


@dataclass
class WorkerSettings:
    name: str = "noob"
    jobs: Path = Path("/var/lib/noobia/agent/jobs")
    stop_file: Path = Path("/var/lib/noobia/agent/stop")
    thought_file: Path = Path("/var/lib/noobia/thought.txt")
    command: list = field(default_factory=lambda: ["/usr/bin/python3", str(HERE / "agent.py"), "--stdin"])
    user_env: str = "NOOBIA_AGENT_USER"
    timeout_s: float = 360.0
    max_job_retries: int = 2      # bounded requeues after a timeout kill (G3)
    max_unreachable_retries: int = 6   # a message no inference service could be reached for: about 30 min in all
    retry_delay_s: float = 30.0   # base requeue delay; doubles per attempt, capped at 3600 s
    max_event_attempts: int = 3   # Council #3 (#1204): failed-job count before an event is visibly marked 'gave_up' (never silently acked)
    max_reply_retries: int = 200  # G11: bounded outbox attempts before quarantine (~100 min at the 30 s cadence)
    power_mode: Path = Path("/var/lib/noobia/power-mode")
    events_db: Path | None = None
    action_ledger: Path | None = None
    replay_enabled: bool = True
    replay_interval_s: float = 30.0
    reply_url: str | None = None          # Aigel's agent_response endpoint
    reply_key: Path | None = None         # the Noob's Aigel key (signs replies)
    backends: list = field(default_factory=list)
    ready: dict = field(default_factory=dict)
    allow_cloud_fallback: bool = False    # G1: explicit consent gate (default off)
    cloud_daily_token_limit: int = 0      # 0 = track only, no local daily cutoff
    cloud_usage_file: Path | None = None  # UTC-day token ledger written by agent.py
    gpu_ticket_timeout_s: float = 180.0   # wait for Nexus GPU ticket before spillover
    view_log: Path | None = None          # Noob's sense log for bounded cloud_fallback_fired notice
    token_counter_url: str | None = None  # shared Nexus token-counter server (services.token_counter)

    @classmethod
    def from_noob(cls, noob) -> "WorkerSettings":
        cfg = noob.config
        a = cfg.get("agent") or {}
        w = a.get("worker") or {}
        paths = cfg.get("paths") or {}
        s = cls(name=noob.name, backends=noob.brain_backends(private=False))
        if paths.get("jobs"):
            s.jobs = Path(paths["jobs"])
        for attr in ("stop_file", "thought_file", "action_ledger"):
            if w.get(attr):
                setattr(s, attr, Path(w[attr]))
        for attr in ("command", "user_env", "timeout_s", "max_job_retries", "retry_delay_s",
                     "max_unreachable_retries", "max_event_attempts", "max_reply_retries", "ready", "replay_enabled",
                     "replay_interval_s", "gpu_ticket_timeout_s"):
            if attr in w:
                setattr(s, attr, w[attr])
        if "allow_cloud_fallback" in w:
            s.allow_cloud_fallback = bool(w["allow_cloud_fallback"])
        elif "allow_cloud_fallback" in a:
            s.allow_cloud_fallback = bool(a["allow_cloud_fallback"])
        if "cloud_daily_token_limit" in w:
            s.cloud_daily_token_limit = max(0, int(w["cloud_daily_token_limit"]))
        elif "cloud_daily_token_limit" in a:
            s.cloud_daily_token_limit = max(0, int(a["cloud_daily_token_limit"]))
        if a.get("cloud_usage_file"):
            s.cloud_usage_file = Path(a["cloud_usage_file"])
        elif a.get("conversation_file"):
            s.cloud_usage_file = Path(a["conversation_file"]).parent / "cloud_usage.json"
        view = (cfg.get("logs") or {}).get("view")
        if view:
            s.view_log = Path(view)
        s.token_counter_url = noob.url("token_counter")
        if paths.get("power_mode"):
            s.power_mode = Path(paths["power_mode"])
        if paths.get("events_db"):
            s.events_db = Path(paths["events_db"])
        aigel = noob.url("aigel")
        # Aigel switched off: queue no replies for her. Replies already waiting stay on disk, untried.
        if aigel and (cfg.get("autonomy") or {}).get("aigel_enabled", True):
            s.reply_url = aigel.rstrip("/") + "/api/v1/agent_response"
        if (cfg.get("keys") or {}).get("aigel"):
            s.reply_key = Path(cfg["keys"]["aigel"])
        return s


_SETTINGS: WorkerSettings | None = None


def settings() -> WorkerSettings:
    global _SETTINGS
    if _SETTINGS is None:
        try:
            from autonomy.noob import Noob
        except ImportError:
            from common.autonomy.noob import Noob  # type: ignore
        _SETTINGS = WorkerSettings.from_noob(Noob.load())
    return _SETTINGS


def use(new: WorkerSettings) -> None:
    global _SETTINGS
    _SETTINGS = new


def sanitize_text(text: str) -> str:
    """Remove emojis and symbols; replace em- and en-dashes with a comma."""
    text = text.replace("—", ",").replace("–", ",")
    text = re.sub(r"\s*,\s*", ", ", text)
    return "".join(ch for ch in text if not unicodedata.category(ch).startswith("S")).strip()


# -- privileges ------------------------------------------------------------------------------
def agent_command(user=None):
    return list(settings().command)


def _no_new_privs():
    import ctypes
    if ctypes.CDLL(None, use_errno=True).prctl(PR_SET_NO_NEW_PRIVS, 1, 0, 0, 0) != 0:
        raise OSError(ctypes.get_errno(), "prctl(NO_NEW_PRIVS) failed")


def agent_privileges(user=None):
    """Popen arguments that run the agent as USER: setgroups([]), setgid, setuid.
    A root process that switches to a non-zero uid loses every capability.
    Empty user (the default) = as today (root). BusyBox setpriv has no --reuid,
    so Python drops the privileges itself."""
    import pwd
    user = os.environ.get(settings().user_env, "") if user is None else user
    if not user:
        return {}
    pw = pwd.getpwnam(user)
    if pw.pw_uid == 0:
        raise ValueError("the agent user must not be root")
    return {"user": pw.pw_uid, "group": pw.pw_gid, "extra_groups": [], "preexec_fn": _no_new_privs}


# -- may she work now? -------------------------------------------------------------------------
def is_power_saving() -> bool:
    try:
        path = settings().power_mode
        if path.is_file():
            return path.read_text(encoding="utf-8", errors="ignore").strip().lower().startswith("saving")
    except Exception:
        pass
    return False


def ready() -> bool:
    """Her body allows work: not power saving, and her ready check (battery, heat) passes."""
    if is_power_saving():
        return False
    r = settings().ready or {}
    if not r.get("command") or (r.get("skip_if") and Path(r["skip_if"]).exists()):
        return True
    try:
        result = subprocess.run(r["command"], capture_output=True, timeout=8, check=True)
        state = json.loads(result.stdout)
        battery = state["battery"]
        return ((not r.get("block_on_issues", True) or not state["issues"])
                and battery["capacity_percent"] >= r.get("min_battery_percent", 0)
                and battery["temperature_mC"] < r.get("max_battery_temp_mC", 10**9)
                and state["thermal"]["max_mC"] < r.get("max_thermal_mC", 10**9)
                and (battery["current_mA_signed"] >= r.get("charging_mA", 0)
                     or battery["capacity_percent"] >= r.get("enough_battery_percent", 0)))
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError):
        return False


def read_key(path) -> str:
    key = Path(path).read_text().strip()
    if not key or len(key) > 512 or "\n" in key or "\r" in key:
        raise RuntimeError("Invalid inference credential")
    return key


def _cloud_budget_ok(now: float | None = None, limit: int | None = None, provider: str | None = None,
                     hourly_token_limit: int = 0, daily_request_limit: int = 0,
                     hourly_request_limit: int = 0, minute_request_limit: int = 0) -> bool:
    s = settings()
    cap = s.cloud_daily_token_limit if limit is None else int(limit)
    h_tok = int(hourly_token_limit or 0)
    d_req = int(daily_request_limit or 0)
    h_req = int(hourly_request_limit or 0)
    m_req = int(minute_request_limit or 0)
    if cap <= 0 and h_tok <= 0 and d_req <= 0 and h_req <= 0 and m_req <= 0:
        return True
    if provider and now is None and s.token_counter_url:
        req = urllib.request.Request(
            s.token_counter_url.rstrip("/") + "/v1/check",
            data=json.dumps({
                "provider": provider, "noob": s.name,
                "daily_token_limit": cap, "hourly_token_limit": h_tok,
                "daily_request_limit": d_req, "hourly_request_limit": h_req,
                "minute_request_limit": m_req,
            }).encode("utf-8"),
            headers={"Content-Type": "application/json", "User-Agent": "NoobAgent/1"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=1.5) as resp:
                if resp.status == 200:
                    data = json.load(resp)
                    if isinstance(data, dict) and "allowed" in data:
                        return bool(data["allowed"])
        except Exception:
            pass
    if not s.cloud_usage_file:
        return True
    ts = time.time() if now is None else now
    today = time.strftime("%Y-%m-%d", time.gmtime(ts))
    hour = time.strftime("%Y-%m-%dT%H", time.gmtime(ts))
    minute = time.strftime("%Y-%m-%dT%H:%M", time.gmtime(ts))
    try:
        data = json.loads(s.cloud_usage_file.read_text(encoding="utf-8"))
        if isinstance(data, dict) and data.get("date") == today:
            entry = (data.get("by_provider") or {}).get(provider, {}) if (
                provider and isinstance(data.get("by_provider"), dict) and provider in data["by_provider"]
            ) else data
            same_hr = entry.get("hour") == hour
            same_min = entry.get("minute") == minute
            if cap > 0 and int(entry.get("tokens", 0)) >= cap:
                return False
            if h_tok > 0 and same_hr and int(entry.get("hour_tokens", 0)) >= h_tok:
                return False
            if d_req > 0 and int(entry.get("calls", 0)) >= d_req:
                return False
            if h_req > 0 and same_hr and int(entry.get("hour_calls", 0)) >= h_req:
                return False
            if m_req > 0 and same_min and int(entry.get("minute_calls", 0)) >= m_req:
                return False
    except (OSError, ValueError, TypeError):
        pass
    return True


def cloud_available() -> bool:
    """True only when G1 consent gate is on and at least one cloud provider is within budget with a readable key."""
    s = settings()
    if not s.allow_cloud_fallback:
        return False
    for b in s.backends:
        if b.get("tier") == "cloud" and b.get("key_path"):
            cap = int(b.get("daily_token_limit", 0) or 0) or s.cloud_daily_token_limit
            if not _cloud_budget_ok(
                    limit=cap, provider=b.get("name"),
                    hourly_token_limit=b.get("hourly_token_limit", 0),
                    daily_request_limit=b.get("daily_request_limit", 0),
                    hourly_request_limit=b.get("hourly_request_limit", 0),
                    minute_request_limit=b.get("minute_request_limit", 0)):
                continue
            try:
                read_key(b["key_path"])
                return True
            except (OSError, RuntimeError):
                continue
    return False


_LAST_CLOUD_SENSE_AT = 0.0
CLOUD_SENSE_COOLDOWN_S = 900.0


def emit_cloud_fallback_signal(reason: str, now: float | None = None) -> None:
    """Loud, bounded signal when a job routes to cloud fallback (G1)."""
    global _LAST_CLOUD_SENSE_AT
    print(json.dumps({"event": "cloud_fallback_fired", "reason": reason}), flush=True)
    ts = time.monotonic() if now is None else now
    if _LAST_CLOUD_SENSE_AT and (ts - _LAST_CLOUD_SENSE_AT) < CLOUD_SENSE_COOLDOWN_S:
        return
    _LAST_CLOUD_SENSE_AT = ts
    view = settings().view_log
    if not view:
        return
    try:
        stamp = time.strftime("%b %d %H:%M:%S", time.localtime())
        line = f"{stamp} {settings().name} cloud_fallback_fired: reason={reason}\n"
        with view.open("a", encoding="utf-8") as f:
            f.write(line)
    except OSError:
        pass


def take_gpu_ticket_status(timeout: float | None = None) -> tuple[str | None, str | None, str | None, str]:
    """Take a number in Nexus's Priority GPU queue before claiming pending jobs.

    Returns (ticket, base, key, status) where status is 'ok', 'timeout', 'unreachable', or 'none'.
    """
    wait_s = float(settings().gpu_ticket_timeout_s if timeout is None else timeout)
    for b in settings().backends:
        tier, base, key_path = b.get("tier"), b.get("base_url", ""), b.get("key_path")
        if tier in ("nexus", "local") and base:
            root = (base[:-3] if base.endswith("/v1") else base).rstrip("/")
            try:
                key = read_key(key_path) if key_path else ""
            except (OSError, RuntimeError):
                return None, None, None, "unreachable"
            headers = {"Content-Type": "application/json"}
            if key:
                headers["Authorization"] = "Bearer " + key
            body = json.dumps({"priority": "high", "ttl_s": 30}).encode("utf-8")
            req = urllib.request.Request(root + "/gpu/ticket", data=body, headers=headers, method="POST")
            try:
                with urllib.request.urlopen(req, timeout=wait_s) as response:
                    if response.status == 200:
                        data = json.loads(response.read().decode("utf-8"))
                        tid = data.get("ticket")
                        if isinstance(tid, str) and tid:
                            return tid, root, key, "ok"
            except TimeoutError:
                return None, None, None, "timeout"
            except urllib.error.URLError as exc:
                if isinstance(getattr(exc, "reason", None), TimeoutError):
                    return None, None, None, "timeout"
                return None, None, None, "unreachable"
            except Exception:
                return None, None, None, "unreachable"
            return None, None, None, "none"
    return None, None, None, "none"


def take_gpu_ticket(timeout: float | None = None) -> tuple[str | None, str | None, str | None]:
    """Backwards-compatible wrapper returning (ticket, base, key)."""
    return take_gpu_ticket_status(timeout=timeout)[:3]


def release_gpu_ticket(ticket: str | None, base: str | None, key: str | None) -> None:
    """Release an unredeemed GPU ticket immediately if we ended up not running."""
    if not ticket or not base:
        return
    headers = {"Authorization": "Bearer " + key} if key else {}
    req = urllib.request.Request(f"{base}/gpu/ticket/{ticket}", headers=headers, method="DELETE")
    try:
        with urllib.request.urlopen(req, timeout=3):
            pass
    except Exception:
        pass


def inference_ready() -> bool:
    """Keep a job pending until her inference can start. A private brain that answers
    but is unhealthy means wait: never fall through to cloud credits for that."""
    for b in settings().backends:
        tier, base, key_path = b.get("tier"), b.get("base_url", ""), b.get("key_path")
        if tier in ("nexus", "local"):
            health = (base[:-3] if base.endswith("/v1") else base).rstrip("/") + "/health"
            try:
                with urllib.request.urlopen(health, timeout=2) as response:
                    if response.status != 200:
                        return False
                if key_path:
                    read_key(key_path)
                return True
            except urllib.error.HTTPError:
                return False
            except (OSError, urllib.error.URLError):
                continue
            except RuntimeError:
                return False
        elif tier == "cloud" and key_path:
            if cloud_available():
                return True
            continue
    return False


# -- one job ---------------------------------------------------------------------------------
current = None
stopping = False


def stop(_signum, _frame):
    global stopping
    stopping = True
    if current is not None and current.poll() is None:
        try:
            os.killpg(current.pid, signal.SIGTERM)
        except ProcessLookupError:
            pass


def get_action_ledger(queue=None):
    """Return the worker's durable ActionLedger (adjacent to queue.root unless configured)."""
    s = settings()
    base = Path(queue.root).parent if queue is not None else s.jobs.parent
    path = s.action_ledger or (base / "action_ledger.sqlite3")
    try:
        from autonomy.agent.action_ledger import ActionLedger
    except ImportError:
        from common.autonomy.agent.action_ledger import ActionLedger  # type: ignore
    return ActionLedger(path)


def run_replay_pass(queue) -> dict | None:
    """Reconcile delivered-but-unacked events and replay only safe zero-dispatch ones (#1372)."""
    s = settings()
    if stopping or not s.events_db or not s.replay_enabled or s.stop_file.exists():
        return None
    try:
        from events import EventStore
        try:
            from autonomy.agent.replay import reconcile_and_replay
        except ImportError:
            from common.autonomy.agent.replay import reconcile_and_replay  # type: ignore
        store = EventStore(str(s.events_db), noob_name=s.name)
        ledger = get_action_ledger(queue)
        res = reconcile_and_replay(store, queue, ledger, stopping=stopping, stop_file=s.stop_file)
        if res["acked_from_done"] or res["held_after_tool_dispatch"] or res["replayed_jobs"]:
            print(json.dumps({"event": "replay_reconciled", **res}), flush=True)
        return res
    except Exception as exc:
        print(json.dumps({"event": "replay_pass_failed", "reason": type(exc).__name__}), flush=True)
        return None


def recover_orphans(queue) -> None:
    """Finish *.running orphans left by a crash; hold any that already dispatched tools."""
    s = settings()
    ledger = get_action_ledger(queue)
    for orphan in sorted(Path(queue.root).glob("*.running")):
        oid = orphan.stem
        try:
            eids = queue.get_event_ids(oid)
            if ledger.has_any_dispatch(oid):
                ledger.mark_job_pending_ambiguous(oid)
                ledger.hold_events(eids, oid, reason="held_after_tool_dispatch")
                queue.finish(oid, False, "Worker restarted after tool dispatch; held for review")
                print(json.dumps({"event": "orphan_held_after_tool_dispatch",
                                  "job_id": oid, "event_ids": eids}), flush=True)
            else:
                queue.finish(oid, False, "Worker restarted before completion")
        except QueueError:
            print(json.dumps({"event": "orphan_recovery_failed", "job_id": oid}), flush=True)


def ack_events(event_ids) -> None:
    """Mark the events this job answered as handled in her events store."""
    db = settings().events_db
    if not event_ids or not db:
        return
    try:
        from events import EventStore
        EventStore(str(db), noob_name=settings().name).ack(event_ids)
    except Exception as exc:
        print(json.dumps({"event": "event_ack_failed", "reason": type(exc).__name__}), flush=True)


def record_failed_events(event_ids, reason) -> None:
    """Council #3 (#1204): a job that failed does not ack its events.
    Count the failure per event, and at the attempt cap leave a visible
    'gave_up' mark instead of a silent ack, so a poison event is not retried
    forever. Until the cap the event simply stays unacked (durable state);
    automatic redelivery of delivered-but-unacked events is a separate
    deferred change (NA-14), not wired up here."""
    db = settings().events_db
    if not event_ids or not db:
        return
    try:
        from events import EventStore
        gave = EventStore(str(db), noob_name=settings().name).record_failure(
            event_ids, reason, settings().max_event_attempts)
        print(json.dumps({"event": "events_failure_recorded", "reason": reason,
                          "gave_up": gave}), flush=True)
    except Exception as exc:
        print(json.dumps({"event": "event_failure_record_failed", "reason": type(exc).__name__}), flush=True)


def record_thought(text: str, written_by_tool: bool) -> None:
    """Append her final words to her thought file, unless a tool (her speech) already did."""
    path = settings().thought_file
    clean = sanitize_text(text.strip()) if text else ""
    if written_by_tool or not clean or (clean.startswith("(") and clean.endswith(")")):
        return
    try:
        existing = path.read_text(encoding="utf-8", errors="replace") if path.is_file() else ""
        if not existing.strip().endswith(clean):
            with path.open("a", encoding="utf-8") as f:
                if existing and not existing.endswith("\n"):
                    f.write("\n")
                f.write(clean + "\n")
    except Exception:
        pass


def _mark(path: Path):
    return (path.stat().st_mtime_ns, path.stat().st_size) if path.is_file() else (0, 0)


def requeue_unreachable(queue, job_id, text):
    """Keep a message whose answer failed only because no inference service could be reached.

    Iris's link drops for some seconds at a time; every provider then fails at once and the
    message was lost for good (2026-12-21). Only for jobs without event IDs: sense events have
    their own replay. Never after a tool or speech was dispatched. Returns True when requeued.
    """
    if text.strip() != "Inference service unavailable":
        return False
    s = settings()
    try:
        if get_action_ledger(queue).has_any_dispatch(job_id):
            return False
        attempts = queue.attempts(job_id)
        if attempts >= s.max_unreachable_retries:
            return False
        delay = min(s.retry_delay_s * (2 ** attempts), 3600.0)
        queue.retry(job_id, delay)
    except (OSError, ValueError, QueueError, sqlite3.Error):
        return False
    print(json.dumps({"event": "job_requeued", "job_id": job_id, "reason": "inference_unreachable",
                      "attempt": attempts + 1, "retry_in_s": delay}), flush=True)
    return True


def run_job(queue, job_id, prompt, gpu_ticket=None, ticket_base=None, ticket_key=None, cloud_spillover=False):
    global current
    print(json.dumps({"event": "job_started", "job_id": job_id}), flush=True)
    try:
        if stopping:
            release_gpu_ticket(gpu_ticket, ticket_base, ticket_key)
            queue.finish(job_id, False, "Agent stopped")
            return
        try:
            env = os.environ.copy()
            env["NOOBIA_AGENT_JOBS_DIR"] = str(queue.root)
            env["NOOBIA_AGENT_JOB_ID"] = str(job_id)
            if gpu_ticket:
                env["NOOBIA_GPU_TICKET"] = str(gpu_ticket)
            else:
                env.pop("NOOBIA_GPU_TICKET", None)
            if cloud_spillover:
                env["NOOBIA_CLOUD_SPILLOVER"] = "1"
            else:
                env.pop("NOOBIA_CLOUD_SPILLOVER", None)
            ledger_path = settings().action_ledger or (Path(queue.root).parent / "action_ledger.sqlite3")
            env["NOOBIA_ACTION_LEDGER"] = str(ledger_path)
            current = subprocess.Popen(agent_command(), stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, start_new_session=True, env=env, **agent_privileges())
        except (OSError, KeyError, ValueError, subprocess.SubprocessError):
            release_gpu_ticket(gpu_ticket, ticket_base, ticket_key)
            queue.finish(job_id, False, "Agent executable unavailable")
            if not stopping:
                record_failed_events(queue.get_event_ids(job_id), "executable_unavailable")
            print(json.dumps({"event": "job_finished", "job_id": job_id, "ok": False,
                              "reason": "executable_unavailable"}), flush=True)
            return
        if stopping and current.poll() is None:
            try:
                os.killpg(current.pid, signal.SIGTERM)
            except ProcessLookupError:
                pass
        before = _mark(settings().thought_file)
        try:
            output, errors = current.communicate(input=prompt.encode("utf-8"), timeout=settings().timeout_s)
        except subprocess.TimeoutExpired:
            os.killpg(current.pid, signal.SIGKILL)
            current.communicate()
            # G3 (Council #2): a timeout against a busy inference is transient, not a verdict.
            # Requeue with bounded exponential backoff; only after the cap is it a hard
            # failure. The event_ids stay attached through the requeue, so her answer
            # still acks the events that woke her.
            s = settings()
            ledger = get_action_ledger(queue)
            if ledger.has_any_dispatch(job_id):
                # Conservative zero-repeat rule (#1372/#1390): never auto-requeue after any
                # tool/speech dispatch; mark pending receipts ambiguous and hold events visibly.
                eids = queue.get_event_ids(job_id)
                ledger.mark_job_pending_ambiguous(job_id)
                ledger.hold_events(eids, job_id, reason="held_after_tool_dispatch")
                queue.finish(job_id, False, "Agent job timed out after tool dispatch; held for review")
                print(json.dumps({"event": "job_held_after_tool_dispatch", "job_id": job_id,
                                  "reason": "timeout", "event_ids": eids}), flush=True)
                return
            try:
                attempts = queue.attempts(job_id)
            except QueueError:
                attempts = s.max_job_retries
            if attempts < s.max_job_retries:
                delay = min(s.retry_delay_s * (2 ** attempts), 3600.0)
                queue.retry(job_id, delay)
                print(json.dumps({"event": "job_requeued", "job_id": job_id,
                                  "reason": "timeout", "attempt": attempts + 1,
                                  "retry_in_s": delay}), flush=True)
            else:
                queue.finish(job_id, False, f"Agent job timed out after {attempts} retries")
                if not stopping:
                    record_failed_events(queue.get_event_ids(job_id), "timeout_after_retries")
                print(json.dumps({"event": "job_finished", "job_id": job_id, "ok": False,
                                  "reason": "timeout", "retries": attempts}), flush=True)
            return
        after = _mark(settings().thought_file)
        written_by_tool = after[0] > before[0] or after[1] > before[1]
        ok = current.returncode == 0 and not stopping
        text = (output if ok else errors or output).decode(errors="replace")
        eids = queue.get_event_ids(job_id)
        if not ok and not stopping and not eids and requeue_unreachable(queue, job_id, text):
            return
        queue.finish(job_id, ok, text or ("Agent stopped" if stopping else "No response"),
                     reply_pending=bool(ok and text and settings().reply_url))
        if ok:
            ack_events(eids)
        elif not stopping:
            record_failed_events(eids, "job_failed")  # a planned stop is not a failure; its events stay unacked (durable; NA-14 redelivery is deferred)
        print(json.dumps({"event": "job_finished", "job_id": job_id, "ok": ok, "event_ids": eids}), flush=True)
        if ok and text:
            record_thought(text, written_by_tool)
    finally:
        current = None
        release_gpu_ticket(gpu_ticket, ticket_base, ticket_key)


def agent_response_headers(payload: bytes, key_path=None) -> dict:
    """Sign the exact response body with her Aigel host key."""
    secret = Path(key_path or settings().reply_key).read_text(encoding="utf-8").strip()
    if not secret:
        raise ValueError("Aigel host key is empty")
    signature = hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()
    return {"Content-Type": "application/json", "X-Noobia-Signature": signature}


def deliver_replies(queue):
    """Retry durable results; the server deduplicates by job ID after ambiguous sends."""
    s = settings()
    if not s.reply_url or not s.reply_key:
        return
    try:
        pending = queue.pending_replies(limit=2)
    except (OSError, ValueError, QueueError) as exc:
        print(json.dumps({"event": "reply_queue_error", "reason": type(exc).__name__}), flush=True)
        return
    for job_id, text in pending:
        try:
            payload = json.dumps({"host": s.name, "job_id": job_id, "text": text.strip(),
                                  "t": time.time()}).encode("utf-8")
            req = urllib.request.Request(s.reply_url, data=payload, headers=agent_response_headers(payload))
            with urllib.request.urlopen(req, timeout=3) as response:
                if response.status != 200:
                    raise RuntimeError("Aigel reply rejected")
            queue.mark_reply_sent(job_id)
        except (OSError, ValueError, RuntimeError, urllib.error.URLError, QueueError) as exc:
            reason = type(exc).__name__
            cap = max(1, int(s.max_reply_retries))
            attempts = 0
            quarantined = False
            try:
                attempts = queue.reply_attempts(job_id) + 1
                if attempts >= cap:
                    queue.quarantine_reply(job_id, reason)
                    quarantined = True
                else:
                    queue.note_reply_attempt(job_id, reason)
            except (OSError, ValueError, QueueError) as book_exc:
                print(json.dumps({"event": "reply_bookkeeping_error", "job_id": job_id,
                                  "reason": type(book_exc).__name__}), flush=True)
            if quarantined:
                print(json.dumps({"event": "reply_quarantined", "job_id": job_id,
                                  "attempts": attempts, "reason": reason}), flush=True)
                continue  # G11: this reply is out of the way; the later ones still flow
            print(json.dumps({"event": "reply_retry_pending", "job_id": job_id,
                              "reason": reason, "attempts": attempts}), flush=True)
            break


def main():
    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGINT, stop)
    s = settings()
    queue = JobQueue(s.jobs)
    recover_orphans(queue)
    run_replay_pass(queue)
    next_reply_attempt = 0.0
    next_replay_attempt = time.monotonic() + max(5.0, float(s.replay_interval_s))
    while not stopping:
        if time.monotonic() >= next_reply_attempt:
            deliver_replies(queue)
            next_reply_attempt = time.monotonic() + 30
        if time.monotonic() >= next_replay_attempt:
            run_replay_pass(queue)
            next_replay_attempt = time.monotonic() + max(5.0, float(s.replay_interval_s))
        if s.stop_file.exists() or not any(s.jobs.glob("*.pending")):
            time.sleep(2)
            continue
        if is_power_saving() or not ready():
            time.sleep(5)
            continue
        if not inference_ready():
            time.sleep(10)
            continue
        # Take a number in Nexus's Priority GPU queue first: while we wait for our
        # number, senses and voice keep piling up in .pending for ONE fresh turn.
        ticket, t_base, t_key, t_status = take_gpu_ticket_status()
        if stopping:
            release_gpu_ticket(ticket, t_base, t_key)
            break
        cloud_spillover = False
        if t_status == "timeout" and cloud_available():
            cloud_spillover = True
            emit_cloud_fallback_signal("gpu_ticket_timeout")
        elif t_status == "unreachable" and cloud_available():
            emit_cloud_fallback_signal("nexus_unavailable")
        job = queue.claim_next()
        if job is None:
            release_gpu_ticket(ticket, t_base, t_key)
            time.sleep(2)
            continue
        run_job(queue, *job, gpu_ticket=ticket, ticket_base=t_base, ticket_key=t_key,
                cloud_spillover=cloud_spillover)


if __name__ == "__main__":
    main()
