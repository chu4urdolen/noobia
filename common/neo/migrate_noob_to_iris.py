#!/usr/bin/env python3
"""One-shot, attended Neo account rename. Run as root in a transient systemd unit.

This changes an existing account, never creates a second identity. The caller
must first run --check and stage this reviewed file on the pinned Neo host.
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import pwd
import grp
import shutil
import subprocess
import sys
import time


OLD = "noob"
NEW = "iris"
OLD_HOME = Path("/home/noob")
NEW_HOME = Path("/home/iris")
UNIT = Path("/etc/systemd/system/noob-neod.service")
SUDOERS = Path("/etc/sudoers.d/90-noobia-iris")
SUDOERS_TEMP = Path("/etc/sudoers.d/.90-noobia-iris.pending")
BACKUPS = Path("/var/lib/noobia/iris-account-migration")
SCRIPTS = (
    "neo-reverse-ssh.sh", "neo-tunnel.conf", "iris-senses-watch.sh", "iris-senses-relay.py",
    "iris-automation-watch.sh", "iris-automation.py", "iris-nrp-watch.sh",
    "iris-nrp-broker.py",
)
EXTRA_GROUPS = (
    "sudo", "adm", "dialout", "tty", "video", "audio", "plugdev",
    "netdev", "i2c", "spi", "gpio", "input", "systemd-journal",
)


def run(*args: str, input_text: str | None = None, check: bool = True,
        timeout_s: float | None = 30) -> subprocess.CompletedProcess:
    return subprocess.run(args, input=input_text, text=True, capture_output=True,
                          timeout=timeout_s, check=check)


def exists_user(name: str) -> bool:
    try:
        pwd.getpwnam(name)
        return True
    except KeyError:
        return False


def check() -> dict:
    if os.geteuid() != 0:
        raise RuntimeError("run as root (sudo -S for preflight only)")
    model = Path("/proc/device-tree/model").read_bytes().rstrip(b"\0").decode()
    if model != "FriendlyARM NanoPi NEO":
        raise RuntimeError(f"wrong board: {model}")
    old = pwd.getpwnam(OLD)
    if old.pw_uid != 1000 or old.pw_dir != str(OLD_HOME) or exists_user(NEW):
        raise RuntimeError("account identity changed; refusing rename")
    if not OLD_HOME.is_dir() or NEW_HOME.exists() or not UNIT.is_file():
        raise RuntimeError("home or service preflight mismatch")
    if not (OLD_HOME / ".ssh/authorized_keys").is_file():
        raise RuntimeError("SSH recovery key missing")
    if SUDOERS.exists() or SUDOERS_TEMP.exists():
        raise RuntimeError("sudoers destination already exists")
    for command in ("visudo", "usermod", "groupmod", "crontab", "systemd-run"):
        if shutil.which(command) is None:
            raise RuntimeError(f"missing command: {command}")
    if "User=noob" not in UNIT.read_text():
        raise RuntimeError("service account differs from expected")
    cron = run("crontab", "-u", OLD, "-l").stdout
    if "/home/noob/iris-senses-watch.sh" not in cron:
        raise RuntimeError("relay watcher missing from crontab")
    return {"board": model, "old_uid": old.pw_uid, "old_home": old.pw_dir,
            "cron_lines": len(cron.splitlines()), "service": str(UNIT),
            "available_groups": [g for g in EXTRA_GROUPS if _group_exists(g)],
            "old_supplementary_groups": [g.gr_name for g in grp.getgrall()
                                          if OLD in g.gr_mem]}


def _group_exists(name: str) -> bool:
    try:
        grp.getgrnam(name)
        return True
    except KeyError:
        return False


def _rewrite(path: Path, old: bytes, new: bytes) -> None:
    if not path.is_file():
        return
    original = path.read_bytes()
    if old not in original:
        return
    mode = path.stat().st_mode & 0o777
    owner = path.stat()
    staged = path.with_name(path.name + ".iris-migration")
    staged.write_bytes(original.replace(old, new))
    os.chown(staged, owner.st_uid, owner.st_gid)
    os.chmod(staged, mode)
    os.replace(staged, path)


def _stop_old() -> None:
    run("systemctl", "stop", "noob-neod.service")
    run("systemctl", "stop", "cron.service")
    run("loginctl", "terminate-user", OLD, check=False)
    run("pkill", "-TERM", "-u", "1000", check=False)
    time.sleep(2)
    run("pkill", "-KILL", "-u", "1000", check=False)


def _start_new() -> None:
    run("systemctl", "daemon-reload")
    run("systemctl", "start", "cron.service")
    run("systemctl", "start", "noob-neod.service")
    run("systemd-run", "--unit=noobia-iris-senses-watch", "--collect",
        "--uid=iris", str(NEW_HOME / "iris-senses-watch.sh"))
    run("systemd-run", "--unit=noobia-iris-reverse-ssh", "--collect",
        "--uid=iris", str(NEW_HOME / "neo-reverse-ssh.sh"))
    run("systemctl", "is-active", "--quiet", "noob-neod.service")
    run("runuser", "-u", NEW, "--", "sudo", "-k", "-n", "true")


def rollback() -> dict:
    marker = BACKUPS / "state.json"
    if not marker.is_file() or not (BACKUPS / "crontab.old").is_file():
        raise RuntimeError("no recorded migration to roll back")
    state = json.loads(marker.read_text())
    if state.get("phase") == "rolled_back":
        raise RuntimeError("migration already rolled back")
    run("systemctl", "stop", "noobia-iris-senses-watch.service", check=False)
    run("systemctl", "stop", "noobia-iris-reverse-ssh.service", check=False)
    run("systemctl", "stop", "noob-neod.service", check=False)
    run("systemctl", "stop", "cron.service", check=False)
    if exists_user(NEW):
        run("loginctl", "terminate-user", NEW, check=False)
        run("pkill", "-TERM", "-u", "1000", check=False)
        time.sleep(2)
        run("pkill", "-KILL", "-u", "1000", check=False)
        run("crontab", "-u", NEW, "-r", check=False)
        run("usermod", "-l", OLD, "-d", str(OLD_HOME), "-m", NEW, timeout_s=600)
        if (not exists_user(OLD) or pwd.getpwnam(OLD).pw_uid != 1000
                or pwd.getpwnam(OLD).pw_dir != str(OLD_HOME)
                or not OLD_HOME.is_dir() or exists_user(NEW) or NEW_HOME.exists()):
            raise RuntimeError("rollback home move did not reach expected account state")
    if _group_exists(NEW) and not _group_exists(OLD):
        run("groupmod", "-n", OLD, NEW)
    if not exists_user(OLD) or not OLD_HOME.is_dir():
        raise RuntimeError("old account/home missing after rollback; leave services stopped")
    original_groups = state.get("old_supplementary_groups")
    if not isinstance(original_groups, list) or not all(isinstance(g, str) for g in original_groups):
        raise RuntimeError("original group list missing; leave services stopped")
    run("usermod", "-G", ",".join(original_groups), OLD)
    shutil.copy2(BACKUPS / "noob-neod.service.old", UNIT)
    for name in SCRIPTS:
        saved = BACKUPS / (name + ".old")
        if saved.is_file():
            shutil.copy2(saved, OLD_HOME / name)
            os.chown(OLD_HOME / name, pwd.getpwnam(OLD).pw_uid,
                     pwd.getpwnam(OLD).pw_gid)
    run("crontab", "-u", OLD, "-", input_text=(BACKUPS / "crontab.old").read_text())
    SUDOERS.unlink(missing_ok=True)
    SUDOERS_TEMP.unlink(missing_ok=True)
    run("/usr/sbin/visudo", "-cf", "/etc/sudoers")
    run("systemctl", "daemon-reload")
    run("systemctl", "start", "cron.service")
    run("systemctl", "start", "noob-neod.service")
    run("systemd-run", "--unit=noobia-noob-senses-watch", "--collect",
        "--uid=noob", str(OLD_HOME / "iris-senses-watch.sh"))
    run("systemd-run", "--unit=noobia-noob-reverse-ssh", "--collect",
        "--uid=noob", str(OLD_HOME / "neo-reverse-ssh.sh"))
    marker.write_text(json.dumps({"phase": "rolled_back"}, sort_keys=True) + "\n")
    return {"ok": True, "phase": "rolled_back", "user": OLD}


def apply() -> dict:
    state = check()
    BACKUPS.mkdir(mode=0o700, parents=True, exist_ok=True)
    os.chmod(BACKUPS, 0o700)
    marker = BACKUPS / "state.json"
    if marker.exists():
        raise RuntimeError("prior account migration record exists; inspect it first")
    cron = run("crontab", "-u", OLD, "-l").stdout
    (BACKUPS / "crontab.old").write_text(cron)
    shutil.copy2(UNIT, BACKUPS / "noob-neod.service.old")
    for name in SCRIPTS:
        path = OLD_HOME / name
        if path.is_file():
            shutil.copy2(path, BACKUPS / (name + ".old"))
    SUDOERS_TEMP.write_text("iris ALL=(ALL:ALL) NOPASSWD: ALL\n")
    os.chown(SUDOERS_TEMP, 0, 0)
    os.chmod(SUDOERS_TEMP, 0o440)
    run("/usr/sbin/visudo", "-cf", str(SUDOERS_TEMP))
    phase = "prepared"
    marker.write_text(json.dumps({"phase": phase, **state}, sort_keys=True) + "\n")
    try:
        _stop_old()
        phase = "stopped"
        marker.write_text(json.dumps({"phase": phase, **state}, sort_keys=True) + "\n")
        run("crontab", "-u", OLD, "-r")
        run("usermod", "-l", NEW, "-d", str(NEW_HOME), "-m", OLD, timeout_s=600)
        if (not exists_user(NEW) or pwd.getpwnam(NEW).pw_uid != 1000
                or pwd.getpwnam(NEW).pw_dir != str(NEW_HOME)
                or not NEW_HOME.is_dir() or exists_user(OLD) or OLD_HOME.exists()):
            raise RuntimeError("apply home move did not reach expected account state")
        phase = "renamed"
        marker.write_text(json.dumps({"phase": phase, **state}, sort_keys=True) + "\n")
        run("groupmod", "-n", NEW, OLD)
        available = [g for g in EXTRA_GROUPS if _group_exists(g)]
        run("usermod", "-aG", ",".join(available), NEW)
        _rewrite(UNIT, b"User=noob", b"User=iris")
        for name in SCRIPTS:
            path = NEW_HOME / name
            _rewrite(path, b"/home/noob", b"/home/iris")
            _rewrite(path, b"noob@10.42.77.28", b"iris@10.42.77.28")
        run("crontab", "-u", NEW, "-", input_text=cron.replace("/home/noob", "/home/iris"))
        os.replace(SUDOERS_TEMP, SUDOERS)
        run("/usr/sbin/visudo", "-cf", "/etc/sudoers")
        _start_new()
        phase = "verified"
        marker.write_text(json.dumps({"phase": phase, **state}, sort_keys=True) + "\n")
        return {"ok": True, "phase": phase, "user": NEW, "uid": pwd.getpwnam(NEW).pw_uid,
                "home": str(NEW_HOME), "groups": available}
    except Exception:
        marker.write_text(json.dumps({"phase": phase, **state}, sort_keys=True) + "\n")
        # Preserve evidence and leave the machine in a stopped, inspectable state.
        # An operator uses the backups and a root recovery session; no reboot loop.
        run("systemctl", "stop", "noob-neod.service", check=False)
        raise
    finally:
        SUDOERS_TEMP.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("action", choices=("check", "apply", "rollback"))
    args = parser.parse_args()
    try:
        answer = check() if args.action == "check" else apply() if args.action == "apply" else rollback()
        print(json.dumps({"ok": True, **answer}, sort_keys=True))
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"{type(exc).__name__}: {exc}"}), file=sys.stderr)
        raise SystemExit(1)


if __name__ == "__main__":
    main()
