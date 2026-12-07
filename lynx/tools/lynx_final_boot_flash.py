#!/usr/bin/env python3
"""Guarded operator tool for Lynx's final boot flash (V55w) and its V53 rollback (packet G0.6, G1, G3, C1).

It can write exactly one partition, boot_a, with exactly two images, both pinned by SHA-256.
It never switches slots, erases, formats, or reboots by itself. Every write leaves a 0600 receipt in
lynx/logs/final-boot-{flash,rollback}-*/; check, identity and reboot only print. Rollback depends on
nothing but fastboot, the phone and the V53 image: not on V55w, and not on being able to log.

  check      offline: images, sizes, fastboot binary. No phone contact.
  identity   read-only getvars against the proven V53 preflight. Phone in fastboot.
  flash      check + identity, then ONE write of V55w. Needs --confirm FLASH-V55W-26c0ccc7.
             Refuses if any flash attempt other than the two known V55v ones was recorded (the yeses cover one).
  rollback   check (V53 only) + identity, then V53 back to boot_a. Needs --confirm ROLLBACK-V53-c0474552.
  reboot     plain `fastboot reboot`, after reading the last write's output. Needs --confirm REBOOT.
"""
import argparse
import contextlib
import fcntl
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
SERIAL = "89BYAY5L4T9HFUOV"
SIZE = 67_108_864
FASTBOOT = NOOBIA / "lynx/tools/platform-tools/fastboot"
FASTBOOT_SHA = "a686e2c7e8dc9cf4cba0cb8a2eef05f7b2bd682c925abd032fe203215d80b618"
IMAGES = {
    "flash": (NOOBIA / "lynx/backups/v55w-image-20261207/nord3-principle10-v55w-26c0ccc7.img",
              "26c0ccc76b51d78cbf34fce0702782ddd520ce7bdc333a27f5488be95b41f8a3"),
    "rollback": (NOOBIA / "lynx/backups/alpine-files-20261204-pre-v55/boot-a-v53-known-good.img",
                 "c047455271828cf9bfa90984eea121d8ede8754f6297fc06f33f1e99fb23c75e"),
}
CONFIRM = {"flash": "FLASH-V55W-26c0ccc7", "rollback": "ROLLBACK-V53-c0474552", "reboot": "REBOOT"}
EXPECT = {"product": "k6983v1_64", "unlocked": "yes", "current-slot": "a", "partition-size:boot_a": "4000000"}
INFO = ("slot-successful:a", "slot-unbootable:a", "slot-retry-count:a")
LOGS = NOOBIA / "lynx/logs"
# The two V55v attempts (2026-12-06 and 2026-12-07, both rolled back). Only these receipts may exist before a flash.
EARLIER_ATTEMPTS = {"final-boot-flash-1796585180242073823", "final-boot-flash-1796647832925191463"}
# Clear only after review, with new yeses from Tom and Lynx. Never blocks rollback.
FLASH_BLOCKED = "V55w 26c0ccc7 is reviewed and Lynx said yes; waiting for Tom's yes to this image and the last gates"


class Stop(Exception):
    """A gate failed: nothing further may be sent to the phone by this run."""


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def check(mode: str = "flash") -> dict:
    """flash: both images must be right (no flash without a ready way back). rollback: V53 alone."""
    need = ("rollback",) if mode == "rollback" else ("flash", "rollback")
    try:
        if sha(FASTBOOT) != FASTBOOT_SHA:
            raise Stop("fastboot binary differs from the one in the proven preflight")
        for name in need:
            path, want = IMAGES[name]
            if not path.is_file() or path.is_symlink() or path.stat().st_size != SIZE or sha(path) != want:
                raise Stop(f"{name} image is missing or not the pinned bytes: {path}")
    except OSError as exc:
        raise Stop(f"cannot read a needed file: {exc}")
    return {name: {"path": str(IMAGES[name][0]), "sha256": IMAGES[name][1], "bytes": SIZE} for name in need}


def run(argv: list[str], timeout: float | None) -> tuple[int, str]:
    try:
        p = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, errors="replace", timeout=timeout)
    except subprocess.TimeoutExpired:
        raise Stop(f"no answer in {timeout} s: {' '.join(argv[3:])}")
    except OSError as exc:
        raise Stop(f"could not start fastboot: {exc}")
    return p.returncode, p.stdout


def fastboot(*args: str, timeout: float | None = 15) -> tuple[int, str]:
    return run(["sudo", "-n", str(FASTBOOT), "-s", SERIAL, *args], timeout)


def getvar(name: str) -> str:
    code, out = fastboot("getvar", name)
    for line in out.splitlines():
        if code == 0 and line.startswith(name + ":"):
            return line[len(name) + 1:].strip()
    return f"<no value: exit {code}>"


def identity(allow_other_slot: bool = False) -> dict:
    # Without this, a getvar to an absent phone would wait for it.
    code, listed = run(["sudo", "-n", str(FASTBOOT), "devices"], 15)
    if code or [l.split()[0] for l in listed.splitlines() if l.split()] != [SERIAL]:
        raise Stop(f"expected exactly Lynx ({SERIAL}) in fastboot; exit {code}, saw: {listed.strip() or 'nothing'}")
    got = {k: getvar(k) for k in (*EXPECT, *INFO)}
    bad = [f"{k}={got[k]!r}, expected {v!r}" for k, v in EXPECT.items()
           if got[k] != v and not (allow_other_slot and k == "current-slot" and got[k] == "b")]
    if bad:
        raise Stop("identity mismatch: " + "; ".join(bad))
    return got


def receipt(mode: str) -> Path:
    d = LOGS / f"final-boot-{mode}-{time.time_ns()}"
    d.mkdir(mode=0o700, parents=True)
    return d / "result.json"


def save(path: Path, record: dict) -> None:
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
    with os.fdopen(fd, "w") as f:
        f.write(json.dumps(record, indent=1) + "\n")
        f.flush()
        os.fsync(f.fileno())


@contextlib.contextmanager
def only_one():
    """One write at a time. The lock dies with its process, so it cannot go stale."""
    fd = os.open(FASTBOOT.parent, os.O_RDONLY)   # a directory we already need: nothing to create
    try:
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except OSError:
            raise Stop("another write is still running; let it finish, do not unplug")
        yield
    finally:
        os.close(fd)


def write(mode: str) -> dict:
    with only_one():
        return write_locked(mode)


def write_locked(mode: str) -> dict:
    if mode == "flash" and FLASH_BLOCKED:
        raise Stop(FLASH_BLOCKED)
    if mode == "flash" and [p for p in LOGS.glob("final-boot-flash-*") if p.name not in EARLIER_ATTEMPTS]:
        raise Stop("a V55w flash attempt is already recorded; the yeses cover one. Only rollback is open")
    record = {"mode": mode, "images": check(mode), "identity": identity(allow_other_slot=mode == "rollback"),
              "partition_scope": ["boot_a"], "state": "writing", "started": time.time()}
    path, log_error = None, None
    try:
        path = receipt(mode)
        save(path, record)   # on disk before the write, so an interrupted attempt still counts
    except OSError as exc:
        if mode == "flash":
            raise Stop(f"cannot record the attempt, so not flashing: {exc}")
        log_error = str(exc)
    # No timeout: killing fastboot in the middle of a write is worse than waiting (V53: 1.8 s).
    code, out = fastboot("flash", "boot_a", str(IMAGES[mode][0]), timeout=None)
    ok = code == 0 and sum("OKAY" in l for l in out.splitlines()) >= 2 and "FAILED" not in out
    record.update(state="written-no-reboot" if ok else "WRITE-FAILED", exit_code=code, output=out, finished=time.time())
    try:
        if path:
            save(path, record)
    except OSError as exc:
        log_error = str(exc)
    result = {"ok": ok, "state": record["state"], "receipt": str(path), "output": out}
    if log_error:
        result["receipt_error"] = f"{log_error}; `reboot` may refuse: judge by this output"
    if record["identity"]["current-slot"] != "a":
        result["warning"] = "current slot is not a: do NOT reboot, stop and decide together"
    elif not ok:
        result["next"] = "do NOT reboot; run rollback now" if mode == "flash" else "do NOT reboot; stay in fastboot, decide together"
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("command", choices=("check", "identity", "flash", "rollback", "reboot"))
    ap.add_argument("--confirm", default="")
    args = ap.parse_args(argv)
    try:
        if args.command in CONFIRM and args.confirm != CONFIRM[args.command]:
            raise Stop(f"{args.command} needs --confirm {CONFIRM[args.command]}")
        if args.command == "check":
            out = {"ok": True, "images": check()}
        elif args.command == "identity":
            out = {"ok": True, "identity": identity()}
        elif args.command == "reboot":
            identity()
            last = max(LOGS.glob("final-boot-*/result.json"), key=lambda p: int(p.parent.name.rsplit("-", 1)[1]), default=None)
            try:
                state = json.loads(last.read_text())["state"] if last else "written-no-reboot"
            except (OSError, ValueError, KeyError) as exc:
                state = f"unreadable receipt: {exc}"
            if state != "written-no-reboot":
                raise Stop(f"the last write did not finish cleanly ({last}); do not reboot")
            code, text = fastboot("reboot", timeout=30)
            out = {"ok": code == 0, "output": text}
        else:
            out = write(args.command)
    except Stop as exc:
        out = {"ok": False, "STOP": str(exc)}
    print(json.dumps(out, indent=1))
    return 0 if out["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
