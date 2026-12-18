"""The end of a power cut (Tom, 2026-12-18): everyone finishes, and the last one ready switches off Lynx, then Iris, then Nexus.

  nexus-power ready --by NAME           "my work is safe"; the answer says who is still missing, or that you are the last
  nexus-power shutdown --by NAME        the last one does this; after the last call any ready Noob may, without waiting
  nexus-power shutdown --by NAME --check     says what would happen now and switches nothing

A Noob decides and does it, never a service (Principle 10). Both commands work only while the UPS itself says "battery", and
that is asked again before every step: if the mains is back, it stops there. Lynx and Iris get up to 90 s to end
the thought they are in and the one waiting behind it, usually the message about the power cut itself (Iris asked for that).
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import nexus_power_watch as power

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "forge_talk"))
ON_NEXUS = ("Aria", "Banshee", "Gwyn", "Dushich")       # who works on Nexus and has to be ready before it goes off
BUSY_S, GONE_S = 90, 40
CLAIM_S = 300               # a shutdown that died half-way blocks the next one no longer than this
WAIT = "i=0; while ls {jobs} | grep -qE '[.](running|pending)$' && [ $i -lt %d ]; do i=$((i+1)); sleep 1; done; sync; " % BUSY_S
MACHINES = (("Lynx", "lynx_ssh", WAIT.format(jobs="/var/lib/lynx-agent/jobs") + "/sbin/openrc-shutdown -p now"),
            ("Iris", "iris_ssh", WAIT.format(jobs="/home/iris/iris-noobia/jobs") + "sudo -n systemctl poweroff"))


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
    import forge_talk
    try:
        return subprocess.run(getattr(forge_talk, kind)(command), stdin=subprocess.DEVNULL, capture_output=True, text=True, timeout=timeout).returncode
    except (OSError, subprocess.TimeoutExpired):
        return None


def switch_off(name, kind, command, run=ssh, sleep=time.sleep):
    if run(kind, "true", 12) != 0:
        return f"{name} cannot be reached: left alone"
    run(kind, command, BUSY_S + 30)             # the link usually breaks off here: that is the machine going down
    for _ in range(GONE_S // 5):
        if run(kind, "true", 8) != 0:
            return f"{name} is off"
        sleep(5)
    return f"{name} still answers: it did not switch off"


def poweroff():
    return subprocess.run(["sudo", "-n", "systemctl", "poweroff"], timeout=30).returncode


def shutdown(db, name, check=False, live=on_battery, who=present, off=switch_off, last=poweroff, say=lambda t: print(t, flush=True)):
    cut, done = state(db)
    missing = [n for n in who() if n not in done]
    why = ("there is no power cut now" if not cut or not live() else f"you have not said you are ready: nexus-power ready --by {name}" if name not in done
           else f"still working: {', '.join(missing)}" if missing and not cut["low"] else None)
    if check or why:
        return {"ok": not why, "switched_off": [], "reason": why, "would_switch_off": [m[0] for m in MACHINES] + ["Nexus"]}
    now = time.time()
    with db:            # two last ones at the same moment: only one gets it
        mine = db.execute("UPDATE cut SET claimed=?, claimed_by=? WHERE id=? AND (claimed IS NULL OR claimed<?)", (now, name, cut["id"], now - CLAIM_S)).rowcount
    if not mine:
        return {"ok": False, "switched_off": [], "reason": "another Noob is already switching off"}
    results = []
    for machine in (*MACHINES, None):
        if not live():
            with db:
                db.execute("UPDATE cut SET claimed=NULL, claimed_by=NULL WHERE id=?", (cut["id"],))
            return {"ok": False, "switched_off": results, "reason": "the mains power is back: stopped here"}
        if machine:
            results.append(off(*machine))
            say(results[-1])
    say("Nexus goes off now")
    code = last()
    return {"ok": code == 0, "switched_off": results, "reason": None if code == 0 else f"poweroff gave exit {code}"}


def command(action, name, check=False, here=False):
    from contextlib import closing
    with closing(power.connect()) as db:
        result = ready(db, name) if action == "ready" else shutdown(db, name, check or not here)
    if action == "shutdown" and result["ok"] and not check and not here:
        log = power.DB.with_name("power-down.log")          # on its own: it takes minutes, and a terminal may give up before
        with log.open("a") as out:
            subprocess.Popen([sys.executable, power.__file__, "shutdown", "--by", name, "--here"], stdin=subprocess.DEVNULL,
                             stdout=out, stderr=subprocess.STDOUT, start_new_session=True)
        result = {"ok": True, "started": "Lynx, then Iris, then Nexus; it stops by itself if the mains comes back", "log": str(log)}
    print(json.dumps(result, ensure_ascii=False))
    return 0 if result["ok"] else 3
