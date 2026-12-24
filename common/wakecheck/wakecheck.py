#!/usr/bin/env python3
"""Wake check: when an autonomous Noob's machine starts, is the Noob really awake?  (Tom, 2026-12-17)

It runs on Nexus, in the forge presence service, so it works even when the Noob's own services are the
thing that is broken (as Iris's were that day). For each new boot of Lynx, Iris, Argus or Rose:

1. wait until the machine has had time to start, then check it (look.py over SSH; Lynx: lynx-selftest too);
2. a problem must be there twice, a minute apart, to count;
3. keep Rose's boot report on Nexus. The other Noobs receive the result in their sense log.
4. if something is wrong, tell the Forge: one Noob after another until a message gets through, and again
   every minute while nobody can be reached. Later, tell the same Noob when it is fixed.

It repairs nothing, and it cannot tell a Noob that never started from one that is switched off.

  wakecheck.py status          the last result for each Noob
  wakecheck.py check NAME      check now; writes and tells nothing
Switch it off: touch ~/.config/noobia/wakecheck-off
"""

from __future__ import annotations

import argparse
import base64
import json
import os
from pathlib import Path
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path[:0] = [str(HERE.parent / "forge_talk"), str(HERE.parent / "autonomy")]
import forge_talk as ft  # noqa: E402
import sense  # noqa: E402

STATE = Path.home() / ".local/state/noobia/wakecheck.json"
OFF = Path.home() / ".config/noobia/wakecheck-off"
SENDER = "Wake check"
TELL = ("Aria", "Banshee", "Gwyn", "Dushich", "Argus")   # in this order, until one gets it
CONFIRM_S, RECHECK_S = 60, 300

NOOBS = {
    "rose": {"settle_s": 300, "name": "Rose", "write_sense": False, "check_failed": False,
             "pause": "/home/rose/.config/rose-chat/autonomy.disable",
             "rest": "/home/rose/.config/rose-chat/autonomy.rest",
             "user_units": ["rose-chat.service", "rose-senses.service",
                            "rose-autonomyd.service", "rose-reflexd.service"]},
    "lynx": {"settle_s": 900, "selftest": True, "jobs": "/var/lib/lynx-agent/jobs",
             "processes": {"her agent": r"lynx-agent-worker", "her autonomy": r"autonomyd\.py"}},
    "iris": {"settle_s": 240, "user_services": True, "jobs": "/home/iris/iris-noobia/jobs",
             "view": "/home/iris/iris-noobia/autonomy/senses.log",
             "processes": {"her agent": r"bin/iris-agent-worker", "her autonomy": r"bin/iris-autonomyd",
                           "her senses": r"bin/iris-senses", "the link to her ESP32": r"iris-nrp-broker\.py"}},
    "argus": {"settle_s": 300, "boot_pack": True,
              "units": ["argus-historian-worker.service", "argus-wire.timer",
                        "argus-watcher-report.timer", "argus-capture-gap.timer"]},
}

WRITE_SENSE = r"""
import base64, json, sys, syslog
a = json.loads(base64.b64decode(sys.argv[1]))
if a["view"]:
    with open(a["view"], "a", encoding="utf-8") as f:
        f.write("noobia-sense: " + a["line"] + "\n")
else:
    syslog.openlog("noobia-sense", syslog.LOG_PID, syslog.LOG_USER)
    syslog.syslog(syslog.LOG_NOTICE, a["line"])
print("WRITTEN")
"""


def remote(key: str, script: str, arg: dict, timeout: float = 60) -> str:
    """Run a Python script on the Noob's machine. Both travel on stdin: Lynx's link resets long commands."""
    b64 = base64.b64encode(json.dumps(arg).encode()).decode()
    argv = {"lynx": lambda: ft.lynx_ssh("python3 -"), "iris": lambda: ft.iris_ssh("python3 -"),
            "rose": lambda: ft.syra_ssh("python3 -"),
            "argus": lambda: ft.ARGUS_SSH + ["python3", "-"]}[key]()
    run = ft._run(argv, timeout=timeout, input=f"import sys\nsys.argv = ['-', {b64!r}]\n" + script)
    if run.returncode:
        raise RuntimeError((run.stderr.strip() or f"exit {run.returncode}")[-200:])
    return run.stdout


def selftest_problems() -> list[str]:
    run = subprocess.run([sys.executable, str(NOOBIA / "lynx/tools/selftest/lynx_selftest.py"), "run", "--json"],
                         capture_output=True, text=True, timeout=150)
    return [f"{r['id']}: {r['detail'][:120]}" for r in json.loads(run.stdout)["results"] if r["status"] == "fail"]


def check(key: str) -> dict:
    """One look at the Noob's machine: {boot_id, uptime_s, problems}. Raises if it cannot be reached."""
    found = json.loads(remote(key, (HERE / "look.py").read_text(), NOOBS[key]))
    if NOOBS[key].get("selftest"):
        try:
            found["problems"] += selftest_problems()
        except Exception as exc:
            found["problems"].append(f"lynx-selftest did not run ({type(exc).__name__})")
    return found


def tell_forge(about: str, message: str, first: str | None = None) -> str | None:
    """Try one Noob after another; the name of the first who got it, or None."""
    for name in sorted(TELL, key=lambda n: n != first):
        if name == about:
            continue
        try:
            result = ft.say(SENDER, name, message)
        except Exception:      # offline, no open conversation, link trouble: try the next
            continue
        if result.get("ok"):
            return name
    return None


def after_cut(name: str, since: float | None) -> bool:
    if not since:
        return False
    if str(HERE.parent / "services") not in sys.path:
        sys.path.append(str(HERE.parent / "services"))
    import nexus_power_down
    return nexus_power_down.after_cut(name, since)


def ago(seconds: float) -> str:
    return f"{seconds / 3600:.0f} hours" if seconds >= 5400 else f"{max(1, round(seconds / 60))} minutes"


def pack_boot(key: str, boot_id: str) -> dict:
    """Pack up Argus's previous conversation once per boot_id before the wake line lands.

    Inner Codex limit (240 s) is strictly shorter than outer SSH timeout (300 s), so a slow turn
    exits cleanly with kept_old=True before SSH can time out. If SSH itself fails, report status
    unknown rather than claiming the old conversation was kept.
    """
    if key != "argus":
        return {"packed": False}
    argv = ft.ARGUS_SSH + ["python3", str(NOOBIA / "argus/tools/argus_web_chat.py"),
                           "--boot-pack", boot_id, "--limit-s", "240"]
    run = ft._run(argv, timeout=300)
    if run.returncode or not run.stdout.strip():
        return {"packed": False, "unknown": True, "problem": (run.stderr.strip() or f"exit {run.returncode}")[-200:]}
    try:
        return json.loads(run.stdout.strip())
    except ValueError:
        return {"packed": False, "unknown": True, "problem": "invalid JSON from argus_web_chat --boot-pack"}


def wake_line(found: dict, slept_s: float | None, told: str | None, power_cut: bool = False,
              pack_note: str = "") -> str:
    bad = found["problems"]
    text = "You woke up " + ago(found["uptime_s"]) + " ago"
    text += f", after {ago(slept_s)} away. " if slept_s and slept_s > 60 else ". "
    if power_cut:       # Lynx's wish, 2026-12-18
        text += "There was a power cut and you were switched off properly. The power is back" + (". " if bad else ", and all is well. ")
    text += ("The wake check found: " + "; ".join(bad)[:300] + ". " + (f"{told} knows." if told else
             "I am still looking for someone to tell.")) if bad else "The wake check found nothing wrong."
    if pack_note:
        text += " " + pack_note
    return sense.format_line(20, "wake", "up", {"boot": found["boot_id"][:8], "problems": len(bad)}, text)


class WakeCheck:
    def __init__(self, check=check, tell=tell_forge, write=None, pack=None, state_file: Path = STATE, clock=time.time):
        self.check, self.tell, self.clock, self.state_file = check, tell, clock, state_file
        self.write = write or (lambda key, line: remote(key, WRITE_SENSE,
                                                        {"view": NOOBS[key].get("view"), "line": line}))
        self.pack = pack or pack_boot
        try:
            self.state = json.loads(state_file.read_text())
        except (OSError, ValueError):
            self.state = {}

    def tick(self, rows: dict) -> None:
        """Call often with the presence rows; it works only on a new boot or an open problem."""
        for key in NOOBS:
            row = rows.get(key) or {}
            if not row.get("online") or not row.get("boot_id") or row.get("stale"):
                continue
            try:
                self.one(key, row)
            except Exception as exc:       # the machine went away meanwhile; the next tick tries again
                print(f"wake check {key}: {type(exc).__name__}: {str(exc)[:200]}", file=sys.stderr, flush=True)
        ft.write_atomic(self.state_file, json.dumps(self.state, indent=1))

    def one(self, key: str, row: dict) -> None:
        now, s = self.clock(), self.state.setdefault(key, {})
        if s.get("boot_id") != row["boot_id"]:
            s.pop("paused", None)
            s.pop("resting", None)
            s.update(boot_id=row["boot_id"], phase="starting", next=0, told=None, problems=[],
                     slept_from=s.get("last_seen"))
        s["last_seen"] = now
        if s["phase"] == "ok" or now < s["next"]:
            return
        found = self.check(key)
        if found["boot_id"] != s["boot_id"]:
            return                          # rebooted just now: presence will show the new boot
        settle = NOOBS[key]["settle_s"] - found["uptime_s"]
        if s["phase"] == "starting" and settle > 0:
            s["next"] = now + settle
            return
        name = NOOBS[key].get("name") or ft.NOOBS[key].name
        bad = found["problems"]
        if "paused" in found:
            s["paused"] = found["paused"]
            s["resting"] = found.get("resting", False)
        if bad and s["phase"] == "starting":
            s.update(phase="confirming", next=now + CONFIRM_S)
            return
        first_result, was_bad = s["phase"] in ("starting", "confirming"), s["phase"] == "bad"
        pack_note = ""
        if first_result and NOOBS[key].get("write_sense", True) and NOOBS[key].get("boot_pack"):
            try:
                packed = self.pack(key, found["boot_id"])
            except Exception as exc:
                packed = {"packed": False, "unknown": True, "problem": type(exc).__name__}
            if packed.get("busy"):
                s["next"] = now + CONFIRM_S
                return                      # Argus is still answering: retry at next check before writing wake line
            if packed.get("kept_old") and packed.get("problem"):
                pack_note = f"Boot conversation pack-up failed ({packed['problem'][:160]}); your previous conversation was kept."
            elif packed.get("unknown") and packed.get("problem"):
                pack_note = f"Boot conversation pack-up status unknown ({packed['problem'][:160]}); check web_chat_boot.json."
        s.update(problems=bad, checked_at=ft.now_iso())
        if bad:
            s.update(phase="bad", next=now + RECHECK_S)
            if not s["told"]:
                s["told"] = self.tell(name, f"{name} started {ago(found['uptime_s'])} ago but is not well: "
                                      + "; ".join(bad)[:900] + ". Nothing was changed. Look again with: python3 "
                                      f"{HERE / 'wakecheck.py'} check {key}")
                if not s["told"]:
                    s["next"] = now + 60    # nobody on the Forge: keep trying
        else:
            s["phase"] = "ok"
            if was_bad and s["told"]:
                self.tell(name, f"{name} is well now; the problems from the wake check are gone.", first=s["told"])
        print(f"wake check {name}: {'; '.join(bad) or 'well'} (told: {s['told'] or '-'})", flush=True)
        if first_result and NOOBS[key].get("write_sense", True):
            boot_at = now - found["uptime_s"]
            slept = boot_at - s["slept_from"] if s.get("slept_from") else None
            self.write(key, wake_line(found, slept, s["told"], after_cut(name, s.get("slept_from")), pack_note))


def loop(rows, stop) -> None:
    """For the presence service: rows() gives the current presence rows."""
    watcher = WakeCheck()
    while not stop.wait(20):
        if not OFF.exists():
            try:
                watcher.tick(rows())
            except Exception as exc:
                print(f"wake check: {type(exc).__name__}: {exc}", file=sys.stderr, flush=True)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    sub = ap.add_subparsers(dest="cmd", required=True)
    sub.add_parser("status")
    sub.add_parser("check").add_argument("name", type=str.lower, choices=sorted(NOOBS))
    args = ap.parse_args(argv)
    if args.cmd == "status":
        print(STATE.read_text() if STATE.exists() else "no Noob has been checked yet")
        return 0
    try:
        found = check(args.name)
    except Exception as exc:
        print(json.dumps({"ok": False, "error": f"cannot reach {args.name}: {exc}"}))
        return 2
    print(json.dumps({"ok": not found["problems"], **found}, indent=1))
    return 1 if found["problems"] else 0


if __name__ == "__main__":
    sys.exit(main())
