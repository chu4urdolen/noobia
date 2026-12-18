#!/usr/bin/env python3
"""One short message to Argus each evening: the wishes in the journals (he asked for it, 2026-12-18).

Runs on Nexus from argus-wish-nudge.timer, every 15 minutes from 18:00 to 20:45. Once it has gone out, it is quiet until
tomorrow; if Argus cannot be reached it tries again at the next tick, and says nothing more that evening.
Off: touch ~/.config/noobia/argus-wish-nudge-off
"""
from datetime import datetime
import json
import os
from pathlib import Path
import sys

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
STATE = Path.home() / ".local/state/noobia/argus-wish-nudge.json"
OFF = Path.home() / ".config/noobia/argus-wish-nudge-off"
TEXT = ("The evening nudge you asked for: the wishes in the journals. `python3 /noobia/argus/tools/argus_wishes.py candidates "
        "--from DATE --to DATE` lists them since your last look, `list` shows whom you still want to ask, `agenda` what is ready.")
SUNDAY = " It is Sunday: if the agenda holds a wish and everyone is awake, a Council could sit tonight. You decide."


def send(text):
    sys.path.insert(0, str(NOOBIA / "common/forge_talk"))
    import forge_talk
    return forge_talk.say("Evening nudge", "Argus", text, relayed=True, aloud=False)


def nudge(now, deliver=send):
    today = now.date().isoformat()
    if OFF.exists():
        return {"ok": True, "sent": False, "detail": "switched off"}
    try:
        if json.loads(STATE.read_text()).get("sent") == today:
            return {"ok": True, "sent": False, "detail": "already sent today"}
    except (OSError, ValueError, AttributeError):
        pass
    try:
        deliver(TEXT + (SUNDAY if now.weekday() == 6 else ""))
    except (LookupError, OSError, RuntimeError) as error:
        return {"ok": True, "sent": False, "detail": f"not reached, trying again later: {error}"}
    STATE.parent.mkdir(parents=True, exist_ok=True)
    STATE.write_text(json.dumps({"sent": today}))
    return {"ok": True, "sent": True}


if __name__ == "__main__":
    print(json.dumps(nudge(datetime.now()), ensure_ascii=False))
