#!/usr/bin/env python3
"""Daily Nexus backup runner, retention, missed-cycle watchdog, and weekly verify for Argus (#1728).

Policy agreed with Argus (2026-12-18):
- Retention: keep 14 newest daily snapshots + 12 accumulating monthly snapshots
  (one per calendar month YYYYMM). Under tight disk space (< min_free_mb),
  trim monthlies to 6 before ever cutting a daily snapshot. Never prune on a
  failed run, and never delete the newest snapshot.
- Loud failures: open a tracked alert note in forge-db (project 'argus') with
  severity tag (TRANSIENT / INVESTIGATE / MISSED-CYCLE) and ping Argus, Banshee,
  and Aria via forge-say (rate-limited). Close the open alert note and send a
  recovery ping once a verified backup succeeds.
- Missed-cycle watchdog: alert if no verified backup exists within max_age_hours
  (default 30 h), catching silent timer stops.
- Weekly verify: run `argus_backup.py verify <latest>` to prove restorability.
"""

from __future__ import annotations

import argparse
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
from typing import Any

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
BACKUP_DIR = NOOBIA / "argus/private/backups"
STATE_FILE = NOOBIA / "argus/private/backup-state.json"
BACKUP_SCRIPT = NOOBIA / "argus/tools/argus_backup.py"
SNAP_RE = re.compile(r"^(\d{8}T\d{6}Z)$")
ALERT_RECIPIENTS = ("Argus", "Banshee", "Aria")


def _now_utc() -> datetime:
    return datetime.now(timezone.utc)


def parse_snapshot_time(name: str) -> datetime | None:
    if not SNAP_RE.match(name):
        return None
    try:
        return datetime.strptime(name, "%Y%m%dT%H%M%SZ").replace(tzinfo=timezone.utc)
    except ValueError:
        return None


def list_snapshots(backup_dir: Path = BACKUP_DIR) -> list[str]:
    if not backup_dir.is_dir():
        return []
    names = [p.name for p in backup_dir.iterdir() if p.is_dir() and parse_snapshot_time(p.name)]
    return sorted(names, reverse=True)


def compute_retention(
    names: list[str],
    keep_daily: int = 14,
    keep_monthly: int = 12,
) -> tuple[list[str], list[str]]:
    """Return (keep, prune) for valid YYYYMMDDTHHMMSSZ snapshot names.

    Keeps the newest `keep_daily` snapshots, plus up to `keep_monthly` distinct
    calendar months (YYYYMM) from older snapshots (newest snapshot per month).
    """
    valid = sorted((n for n in names if parse_snapshot_time(n)), reverse=True)
    if not valid:
        return [], []
    keep_set: set[str] = set(valid[:max(1, keep_daily)])
    months_kept: set[str] = set()
    for name in valid[max(1, keep_daily):]:
        ym = name[:6]  # YYYYMM
        if ym not in months_kept and len(months_kept) < max(0, keep_monthly):
            months_kept.add(ym)
            keep_set.add(name)
    keep = [n for n in valid if n in keep_set]
    prune = [n for n in valid if n not in keep_set]
    return keep, prune


def classify_severity(error_text: str) -> str:
    low = (error_text or "").lower()
    transient_markers = (
        "connection refused",
        "connection timed out",
        "no route to host",
        "network is unreachable",
        "could not resolve",
        "operation timed out",
        "timed out",
        "ssh:",
        "kex_exchange",
        "connection closed",
        "connection reset",
    )
    if any(m in low for m in transient_markers):
        return "TRANSIENT"
    return "INVESTIGATE"


def load_state(state_file: Path = STATE_FILE) -> dict[str, Any]:
    if not state_file.is_file():
        return {}
    try:
        data = json.loads(state_file.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except (OSError, json.JSONDecodeError):
        return {}


def save_state(state: dict[str, Any], state_file: Path = STATE_FILE) -> None:
    state_file.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
    tmp = state_file.with_suffix(".tmp")
    tmp.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.chmod(tmp, 0o600)
    tmp.replace(state_file)


def _forge_add_note(message: str) -> int | None:
    res = subprocess.run(
        ["forge-db", "--json", "note", "add", "argus", "--by", "Banshee", message],
        capture_output=True, text=True, timeout=30, check=False,
    )
    if res.returncode != 0:
        return None
    try:
        data = json.loads(res.stdout)
        if isinstance(data, dict) and isinstance(data.get("id"), int):
            return data["id"]
    except json.JSONDecodeError:
        pass
    m = re.search(r"#(\d+)", res.stdout)
    return int(m.group(1)) if m else None


def _forge_close_note(note_id: int) -> bool:
    res = subprocess.run(
        ["forge-db", "note", "close", "--by", "Banshee", str(note_id)],
        capture_output=True, text=True, timeout=30, check=False,
    )
    return res.returncode == 0


def _forge_ping(recipients: tuple[str, ...], message: str) -> list[str]:
    delivered: list[str] = []
    for who in recipients:
        try:
            res = subprocess.run(
                ["forge-say", "--from", "Banshee", who, message],
                capture_output=True, text=True, timeout=20, check=False,
            )
            if res.returncode == 0:
                delivered.append(who)
        except (OSError, subprocess.TimeoutExpired):
            pass
    return delivered


def _raise_alert(
    state: dict[str, Any],
    severity: str,
    summary: str,
    now: datetime,
    add_note_fn=_forge_add_note,
    ping_fn=_forge_ping,
    ping_cooldown_hours: float = 6.0,
) -> dict[str, Any]:
    alert = state.get("open_alert") or {}
    note_id = alert.get("note_id")
    created_new = False
    if not note_id:
        note_id = add_note_fn(f"ARGUS BACKUP ALERT [{severity}] ({now.isoformat(timespec='seconds')}): {summary}")
        alert = {
            "note_id": note_id,
            "severity": severity,
            "opened_at": now.isoformat(timespec="seconds"),
            "summary": summary,
            "last_ping_at": None,
        }
        created_new = True
    else:
        alert["severity"] = severity
        alert["summary"] = summary

    should_ping = created_new
    if not should_ping and alert.get("last_ping_at"):
        try:
            last_ping = datetime.fromisoformat(alert["last_ping_at"])
            if (now - last_ping).total_seconds() >= ping_cooldown_hours * 3600:
                should_ping = True
        except ValueError:
            should_ping = True
    elif not alert.get("last_ping_at"):
        should_ping = True

    pinged: list[str] = []
    if should_ping:
        tag = f"#{note_id}" if note_id else "(forge-db note failed)"
        pinged = ping_fn(
            ALERT_RECIPIENTS,
            f"Argus backup alert [{severity}] {tag}: {summary}",
        )
        alert["last_ping_at"] = now.isoformat(timespec="seconds")

    state["open_alert"] = alert
    return {"alert_note_id": note_id, "severity": severity, "pinged": pinged, "new_alert": created_new}


def _resolve_alert(
    state: dict[str, Any],
    recovery_msg: str,
    now: datetime,
    add_note_fn=_forge_add_note,
    close_note_fn=_forge_close_note,
    ping_fn=_forge_ping,
) -> dict[str, Any] | None:
    alert = state.get("open_alert")
    if not alert:
        return None
    note_id = alert.get("note_id")
    add_note_fn(f"ARGUS BACKUP RECOVERED ({now.isoformat(timespec='seconds')}): {recovery_msg} (closing #{note_id})")
    closed = bool(note_id and close_note_fn(int(note_id)))
    pinged = ping_fn(("Argus",), f"Argus backup recovered ({recovery_msg}); closed alert #{note_id}.")
    state.pop("open_alert", None)
    return {"closed_note_id": note_id, "closed": closed, "pinged": pinged}


def run_prune(
    backup_dir: Path = BACKUP_DIR,
    keep_daily: int = 14,
    keep_monthly: int = 12,
    low_disk_monthly: int = 6,
    min_free_mb: int = 2048,
    dry_run: bool = False,
) -> dict[str, Any]:
    names = list_snapshots(backup_dir)
    effective_monthly = keep_monthly
    free_mb = None
    if backup_dir.exists():
        usage = shutil.disk_usage(backup_dir)
        free_mb = usage.free // (1024 * 1024)
        if free_mb < min_free_mb:
            effective_monthly = min(keep_monthly, low_disk_monthly)
    keep, prune = compute_retention(names, keep_daily=keep_daily, keep_monthly=effective_monthly)
    removed: list[str] = []
    if not dry_run:
        for name in prune:
            target = backup_dir / name
            if target.is_dir() and not target.is_symlink():
                shutil.rmtree(target)
                removed.append(name)
    return {
        "kept": len(keep),
        "pruned": removed if not dry_run else prune,
        "effective_monthly": effective_monthly,
        "free_mb": free_mb,
        "dry_run": dry_run,
    }


def _invoke_backup(action: str, folder: Path | None = None, timeout: int = 180) -> tuple[int, str, str]:
    cmd = [sys.executable, str(BACKUP_SCRIPT), action]
    if folder is not None:
        cmd.append(str(folder))
    res = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, check=False)
    return res.returncode, res.stdout.strip(), res.stderr.strip()


def cmd_run(
    backup_dir: Path = BACKUP_DIR,
    state_file: Path = STATE_FILE,
    keep_daily: int = 14,
    keep_monthly: int = 12,
    min_free_mb: int = 2048,
    invoke_fn=_invoke_backup,
    add_note_fn=_forge_add_note,
    close_note_fn=_forge_close_note,
    ping_fn=_forge_ping,
    now_fn=_now_utc,
) -> tuple[int, dict[str, Any]]:
    now = now_fn()
    state = load_state(state_file)
    try:
        rc, out, err = invoke_fn("create", None)
    except subprocess.TimeoutExpired:
        rc, out, err = 1, "", "argus_backup.py create timed out after 180s"

    if rc != 0:
        detail = err or out or f"exit code {rc}"
        sev = classify_severity(detail)
        state["last_failure_at"] = now.isoformat(timespec="seconds")
        state["last_error"] = detail[:400]
        alert_info = _raise_alert(state, sev, f"daily backup failed: {detail[:260]}", now, add_note_fn, ping_fn)
        save_state(state, state_file)
        return 1, {"ok": False, "action": "run", "error": detail, **alert_info}

    try:
        outcome = json.loads(out)
    except json.JSONDecodeError:
        outcome = {"raw": out}
    backup_path = outcome.get("backup") or ""
    state["last_success_at"] = now.isoformat(timespec="seconds")
    state["last_backup"] = backup_path
    state.pop("last_error", None)
    recovery = _resolve_alert(
        state,
        f"verified backup {Path(backup_path).name if backup_path else 'ok'}",
        now, add_note_fn, close_note_fn, ping_fn,
    )
    prune_info = run_prune(
        backup_dir=backup_dir,
        keep_daily=keep_daily,
        keep_monthly=keep_monthly,
        min_free_mb=min_free_mb,
    )
    save_state(state, state_file)
    return 0, {
        "ok": True,
        "action": "run",
        "backup": outcome,
        "prune": prune_info,
        "recovery": recovery,
    }


def cmd_watchdog(
    backup_dir: Path = BACKUP_DIR,
    state_file: Path = STATE_FILE,
    max_age_hours: float = 30.0,
    add_note_fn=_forge_add_note,
    ping_fn=_forge_ping,
    now_fn=_now_utc,
) -> tuple[int, dict[str, Any]]:
    now = now_fn()
    state = load_state(state_file)
    snaps = list_snapshots(backup_dir)
    newest_time: datetime | None = parse_snapshot_time(snaps[0]) if snaps else None
    if state.get("last_success_at"):
        try:
            st_time = datetime.fromisoformat(state["last_success_at"])
            if newest_time is None or st_time > newest_time:
                newest_time = st_time
        except ValueError:
            pass

    if newest_time is None:
        alert_info = _raise_alert(
            state, "MISSED-CYCLE",
            f"no Argus backup snapshot found in {backup_dir} (threshold {max_age_hours:g}h)",
            now, add_note_fn, ping_fn,
        )
        save_state(state, state_file)
        return 1, {"ok": False, "action": "watchdog", "age_hours": None, **alert_info}

    age_hours = (now - newest_time).total_seconds() / 3600.0
    if age_hours > max_age_hours:
        alert_info = _raise_alert(
            state, "MISSED-CYCLE",
            f"no successful Argus backup in {age_hours:.1f}h (threshold {max_age_hours:g}h; last={newest_time.isoformat(timespec='seconds')})",
            now, add_note_fn, ping_fn,
        )
        save_state(state, state_file)
        return 1, {"ok": False, "action": "watchdog", "age_hours": round(age_hours, 2), **alert_info}

    return 0, {
        "ok": True,
        "action": "watchdog",
        "age_hours": round(age_hours, 2),
        "newest": snaps[0] if snaps else state.get("last_backup"),
    }


def cmd_verify_latest(
    backup_dir: Path = BACKUP_DIR,
    state_file: Path = STATE_FILE,
    invoke_fn=_invoke_backup,
    add_note_fn=_forge_add_note,
    ping_fn=_forge_ping,
    now_fn=_now_utc,
) -> tuple[int, dict[str, Any]]:
    now = now_fn()
    state = load_state(state_file)
    snaps = list_snapshots(backup_dir)
    if not snaps:
        alert_info = _raise_alert(
            state, "INVESTIGATE", f"weekly verify found no snapshots in {backup_dir}",
            now, add_note_fn, ping_fn,
        )
        save_state(state, state_file)
        return 1, {"ok": False, "action": "verify-latest", **alert_info}

    latest = backup_dir / snaps[0]
    rc, out, err = invoke_fn("verify", latest)
    if rc != 0:
        detail = err or out or f"exit code {rc}"
        alert_info = _raise_alert(
            state, "INVESTIGATE", f"weekly restore verify FAILED on {snaps[0]}: {detail[:240]}",
            now, add_note_fn, ping_fn,
        )
        save_state(state, state_file)
        return 1, {"ok": False, "action": "verify-latest", "snapshot": snaps[0], "error": detail, **alert_info}

    state["last_verify_at"] = now.isoformat(timespec="seconds")
    state["last_verified_snapshot"] = snaps[0]
    save_state(state, state_file)
    return 0, {"ok": True, "action": "verify-latest", "snapshot": snaps[0], "result": json.loads(out)}


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    sub = parser.add_subparsers(dest="cmd", required=True)
    p_run = sub.add_parser("run", help="create a verified backup, prune old copies, alert/recover")
    p_run.add_argument("--keep-daily", type=int, default=14)
    p_run.add_argument("--keep-monthly", type=int, default=12)
    p_run.add_argument("--min-free-mb", type=int, default=2048)

    p_wd = sub.add_parser("watchdog", help="alert if no verified backup succeeded within max-age-hours")
    p_wd.add_argument("--max-age-hours", type=float, default=30.0)

    sub.add_parser("verify-latest", help="run full restore/integrity verify on the newest backup")

    p_pr = sub.add_parser("prune", help="apply retention policy (supports --dry-run)")
    p_pr.add_argument("--keep-daily", type=int, default=14)
    p_pr.add_argument("--keep-monthly", type=int, default=12)
    p_pr.add_argument("--min-free-mb", type=int, default=2048)
    p_pr.add_argument("--dry-run", action="store_true")

    args = parser.parse_args(argv)
    if args.cmd == "run":
        rc, payload = cmd_run(keep_daily=args.keep_daily, keep_monthly=args.keep_monthly, min_free_mb=args.min_free_mb)
    elif args.cmd == "watchdog":
        rc, payload = cmd_watchdog(max_age_hours=args.max_age_hours)
    elif args.cmd == "verify-latest":
        rc, payload = cmd_verify_latest()
    else:
        payload = run_prune(keep_daily=args.keep_daily, keep_monthly=args.keep_monthly, min_free_mb=args.min_free_mb, dry_run=args.dry_run)
        rc = 0
    print(json.dumps(payload, sort_keys=True))
    return rc


if __name__ == "__main__":
    raise SystemExit(main())
