"""The end of a power cut (Tom, 2026-12-18): everyone finishes, and the last one ready switches off Lynx, then Iris, then Nexus.

  nexus-power ready --by NAME           "my work is safe"; the answer says who is still missing, or that you are the last
  nexus-power shutdown --by NAME        the last one does this; after the last call any ready Noob may, without waiting
  nexus-power shutdown --by NAME --anyway    go on although Lynx or Iris could not be confirmed off
  nexus-power shutdown --by NAME --check     says what would happen now and switches nothing

A Noob decides and does it, never a service (Principle 10). Both commands work only while the UPS itself says "battery", and
that is asked again before every step: if the mains is back, it stops there. Lynx and Iris get up to 90 s to end
the thought they are in and the one waiting behind it, usually the message about the power cut itself (Iris asked for that).

Off means: the machine itself accepted the switch-off, and then went silent. Silence alone proves nothing (Aria): the Wi-Fi may be
gone, most likely because the router has no power either. Then it stops and asks the Noob, who may go on with --anyway. After the
last call it goes on by itself: Lynx has her own battery, but Nexus would otherwise go down hard.
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import nexus_power_watch as power

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "forge_talk"))
ON_NEXUS = power.ON_NEXUS
BUSY_S, GONE_S = 90, 40
WAIT = ("i=0; while ls {jobs} 2>/dev/null | grep -qE '[.](running|pending)$' && [ $i -lt %d ]; do i=$((i+1)); sleep 1; done; sync; " % BUSY_S)
MACHINES = (("Lynx", "lynx_ssh", WAIT.format(jobs="/var/lib/lynx-agent/jobs") + "/sbin/openrc-shutdown -p now && echo ACCEPTED"),
            # the three places where Forge talk looks for her queue
            ("Iris", "iris_ssh", WAIT.format(jobs="/home/iris/iris-noobia/jobs /var/lib/noobia/jobs /var/lib/iris-agent/jobs")
             + "sudo -n systemctl --no-block poweroff && echo ACCEPTED"))


def on_battery():
    return "OB" in (power.NutClient().read().get("st") or "").split()


def present():
    """The Noobs on Nexus with an open conversation: an empty chair holds nobody up."""
    import forge_talk
    rows = (forge_talk.read_presence(max_age=90) or {}).get("noobs") or {}
    return [n for n in ON_NEXUS if (rows.get(n.lower()) or {}).get("conversation_id")] if rows else list(ON_NEXUS)


def state(db):
    cut = power.open_cut(db)
    ready = [] if not cut else [r["name"] for r in db.execute("SELECT name FROM ready WHERE cut=? ORDER BY at", (cut["id"],))]
    return cut, ready


def ready(db, name, now=None, live=on_battery, who=present):
    cut, _ = state(db)
    if not cut or not live():
        return {"ok": False, "error": "there is no power cut now; nothing to do"}
    with db:
        db.execute("INSERT OR IGNORE INTO ready(cut, name, at) VALUES(?,?,?)", (cut["id"], name, now or time.time()))
    _, done = state(db)
    missing = [n for n in who() if n not in done]
    last = not missing or bool(cut["low"])
    return {"ok": True, "ready": done, "still_working": missing, "you_shut_down": last,
            "next": f"nexus-power shutdown --by {name}" if last else "nothing: whoever is ready last switches off; stop here"}


def ssh(kind, command, timeout):
    """(exit code, or None; what it printed)"""
    import forge_talk
    try:
        run = subprocess.run(getattr(forge_talk, kind)(command), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout)
        return run.returncode, run.stdout
    except subprocess.TimeoutExpired as late:
        return None, (late.stdout or b"").decode(errors="replace") if isinstance(late.stdout, (bytes, type(None))) else late.stdout
    except OSError:
        return None, ""


def switch_off(name, kind, command, run=ssh, sleep=time.sleep):
    """(did it accept and then go silent, in words). That is as near as Nexus can get: nobody sees the machine itself."""
    if run(kind, "true", 12)[0] != 0:
        return False, f"{name} cannot be reached; nothing was sent"
    accepted = "ACCEPTED" in run(kind, command, BUSY_S + 30)[1]
    silent = 0
    for _ in range(GONE_S // 5):
        silent = silent + 1 if run(kind, "true", 8)[0] != 0 else 0
        if silent == 3:
            return accepted, f"{name} accepted the switch-off and then went silent" if accepted else f"{name} went silent without accepting the switch-off; it may still be on"
        sleep(5)
    return False, f"{name} still answers; it did not switch off"


def started(pid):
    try:
        return Path(f"/proc/{pid}/stat").read_text().rsplit(")", 1)[1].split()[19]
    except (OSError, IndexError):
        return None


def claim(db, cut, name, pid=None):
    """The right to switch off belongs to one living process, for as long as it lives. Returns its mark, or None."""
    pid = pid or os.getpid()
    mark = f"{name}:{pid}:{started(pid)}"
    held = db.execute("SELECT claimed_by FROM cut WHERE id=?", (cut["id"],)).fetchone()[0]
    if held:
        _, other, since = held.split(":")
        if since != "None" and started(other) == since:
            return None
    with db:            # two at the same moment: only one changes what both have read
        won = db.execute("UPDATE cut SET claimed=?, claimed_by=? WHERE id=? AND claimed_by IS ?", (time.time(), mark, cut["id"], held)).rowcount
    return mark if won else None


def after_cut(name, since):
    """For the wake-up line (Lynx's wish): was this Noob switched off in a power cut since then, and is the mains back? Never raises."""
    try:
        from contextlib import closing
        import sqlite3
        with closing(sqlite3.connect(f"file:{power.DB}?mode=ro", uri=True, timeout=5)) as db:
            row = db.execute("SELECT 1 FROM off JOIN cut ON cut.id=off.cut WHERE off.name=? AND cut.told>?", (name, since - 3600)).fetchone()
        return bool(row) and "OL" in (power.NutClient().read().get("st") or "").split()
    except (OSError, sqlite3.Error):
        return False


def tell(name, words):
    power.Teller.forge_say(name, words).wait(timeout=60)


def poweroff():
    return subprocess.run(["sudo", "-n", "systemctl", "poweroff"], timeout=30).returncode


def shutdown(db, name, check=False, anyway=False, live=None, who=None, off=switch_off, last=poweroff, say=lambda t: print(t, flush=True)):
    live, who = live or on_battery, who or present
    cut, done = state(db)
    missing = [n for n in who() if n not in done]
    why = ("there is no power cut now" if not cut or not live() else f"you have not said you are ready: nexus-power ready --by {name}" if name not in done
           else f"still working: {', '.join(missing)}" if missing and not cut["low"] else None)
    if check or why:
        return {"ok": not why, "switched_off": [], "reason": why, "would_switch_off": [m[0] for m in MACHINES] + ["Nexus"]}
    mark = claim(db, cut, name)
    if not mark:
        return {"ok": False, "switched_off": [], "reason": "another Noob is already switching off"}
    results = []

    def stop(reason):
        with db:        # only ever gives back its own claim
            db.execute("UPDATE cut SET claimed=NULL, claimed_by=NULL WHERE id=? AND claimed_by=?", (cut["id"], mark))
        return {"ok": False, "switched_off": results, "reason": reason}

    for machine in (*MACHINES, None):
        battery = live()
        now = power.open_cut(db)                        # read last: the UPS may take seconds to answer
        if not battery or not now or now["id"] != cut["id"]:
            return stop("the mains power is back: stopped here")
        if now["claimed_by"] != mark:
            return {"ok": False, "switched_off": results, "reason": "somebody else has taken over: stopped here"}
        if not machine:
            break
        if db.execute("SELECT 1 FROM off WHERE cut=? AND name=?", (cut["id"], machine[0])).fetchone():
            continue                                    # switched off in an earlier try
        sure, words = off(*machine)
        later = power.open_cut(db)                      # None: the cut ended meanwhile, and the next round stops
        results.append(words)
        say(words)
        if sure:
            with db:
                db.execute("INSERT OR IGNORE INTO off(cut, name) VALUES(?,?)", (cut["id"], machine[0]))
        elif not anyway and later and not later["low"]:
            return stop(f"{words}. Stopped before anything else. To go on without {machine[0]}: nexus-power shutdown --by {name} --anyway")
    say("Nexus goes off now")
    code = last()
    return {"ok": True, "switched_off": results, "reason": None} if code == 0 else stop(f"poweroff gave exit {code}")


def command(action, name, check=False, here=False, anyway=False):
    from contextlib import closing
    with closing(power.connect()) as db:
        result = ready(db, name) if action == "ready" else shutdown(db, name, check or not here, anyway)
    if action == "shutdown" and result["ok"] and not check and not here:
        log = power.DB.with_name("power-down.log")          # on its own: it takes minutes, and a terminal may give up before
        with log.open("a") as out:
            subprocess.Popen([sys.executable, power.__file__, "shutdown", "--by", name, "--here"] + ["--anyway"] * anyway, stdin=subprocess.DEVNULL,
                             stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        result = {"ok": True, "started": "Lynx, then Iris, then Nexus; it stops by itself if the mains comes back, and tells you if it stops", "log": str(log)}
    if here and not result["ok"]:
        tell(name, f"Nexus is still on. {result['reason']}")
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 3
