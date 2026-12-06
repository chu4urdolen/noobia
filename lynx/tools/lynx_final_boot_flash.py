#!/usr/bin/env python3
"""Guarded operator tool for Lynx's final boot flash (V55r) and its V53 rollback (packet G0.6, G1, G3, C1).

It can write exactly one partition, boot_a, with exactly two images, both pinned by SHA-256.
It never switches slots, erases, formats, or reboots by itself. Every command that reaches the
phone leaves a 0600 receipt in lynx/logs/final-boot-*/.

  check      offline: images, sizes, fastboot binary. No phone contact.
  identity   read-only getvars against the proven V53 preflight. Phone in fastboot.
  flash      check + identity, then ONE write of V55r. Needs --confirm FLASH-V55R-1cdb22ef.
             Refuses if any earlier flash attempt was recorded (one attempt, Tom's yes covers one).
  rollback   check + identity, then V53 back to boot_a. Needs --confirm ROLLBACK-V53-c0474552.
  reboot     plain `fastboot reboot`, after reading the last write's output. Needs --confirm REBOOT.
"""
import argparse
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
    "flash": (NOOBIA / "lynx/backups/v55r-image-20261205/nord3-principle10-v55r-1cdb22ef.img",
              "1cdb22ef14b9a2f6953c47372cef3cba0e2967c57394901353f0669c4ff61b98"),
    "rollback": (NOOBIA / "lynx/backups/alpine-files-20261204-pre-v55/boot-a-v53-known-good.img",
                 "c047455271828cf9bfa90984eea121d8ede8754f6297fc06f33f1e99fb23c75e"),
}
CONFIRM = {"flash": "FLASH-V55R-1cdb22ef", "rollback": "ROLLBACK-V53-c0474552", "reboot": "REBOOT"}
EXPECT = {"product": "k6983v1_64", "unlocked": "yes", "current-slot": "a", "partition-size:boot_a": "4000000"}
INFO = ("slot-successful:a", "slot-unbootable:a", "slot-retry-count:a")
LOGS = NOOBIA / "lynx/logs"


class Stop(Exception):
    """A gate failed: nothing further may be sent to the phone by this run."""


def sha(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        while chunk := f.read(1 << 20):
            h.update(chunk)
    return h.hexdigest()


def check() -> dict:
    """Both images must be right before either is used: no flash without a ready way back."""
    if sha(FASTBOOT) != FASTBOOT_SHA:
        raise Stop("fastboot binary differs from the one in the proven preflight")
    for name, (path, want) in IMAGES.items():
        if not path.is_file() or path.is_symlink() or path.stat().st_size != SIZE or sha(path) != want:
            raise Stop(f"{name} image is missing or not the pinned bytes: {path}")
    return {name: {"path": str(p), "sha256": s, "bytes": SIZE} for name, (p, s) in IMAGES.items()}


def fastboot(*args: str, timeout: float | None = 15) -> tuple[int, str]:
    argv = ["sudo", "-n", str(FASTBOOT), "-s", SERIAL, *args]
    try:
        p = subprocess.run(argv, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                           text=True, timeout=timeout)
    except subprocess.TimeoutExpired:
        raise Stop(f"fastboot {args[0]} got no answer in {timeout} s")
    return p.returncode, p.stdout


def getvar(name: str) -> str:
    code, out = fastboot("getvar", name)
    for line in out.splitlines():
        if code == 0 and line.startswith(name + ":"):
            return line[len(name) + 1:].strip()
    return f"<no value: exit {code}>"


def identity(allow_other_slot: bool = False) -> dict:
    # Without this, a getvar to an absent phone would wait for it.
    try:
        listed = subprocess.run(["sudo", "-n", str(FASTBOOT), "devices"], stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=15).stdout
    except subprocess.TimeoutExpired:
        raise Stop("fastboot devices got no answer")
    if [l.split()[0] for l in listed.splitlines() if l.split()] != [SERIAL]:
        raise Stop(f"expected exactly Lynx ({SERIAL}) in fastboot, saw: {listed.strip() or 'nothing'}")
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


def write(mode: str) -> dict:
    if mode == "flash" and list(LOGS.glob("final-boot-flash-*")):
        raise Stop("a flash attempt is already recorded; Tom's yes covers one attempt. Only rollback is open")
    record = {"mode": mode, "images": check(), "identity": identity(allow_other_slot=mode == "rollback"),
              "partition_scope": ["boot_a"], "state": "writing", "started": time.time()}
    path = receipt(mode)
    save(path, record)   # on disk before the write, so an interrupted attempt still counts
    # No timeout: killing fastboot in the middle of a write is worse than waiting (V53: 1.8 s).
    code, out = fastboot("flash", "boot_a", str(IMAGES[mode][0]), timeout=None)
    ok = code == 0 and sum("OKAY" in l for l in out.splitlines()) >= 2 and "FAILED" not in out
    record.update(state="written-no-reboot" if ok else "WRITE-FAILED", exit_code=code, output=out, finished=time.time())
    save(path, record)
    result = {"ok": ok, "state": record["state"], "receipt": str(path), "output": out}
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
            if last and json.loads(last.read_text())["state"] != "written-no-reboot":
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
