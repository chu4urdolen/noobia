#!/usr/bin/env python3
"""Install packet for Forge talk on Lynx: her forge_say tool, live contact book service, and
the Forge talk paragraph in her instructions. Pinned SSH (lynx_wifi_v19_contact.ssh_command).

  install_lynx.py preflight | install | verify | rollback

Files (source -> Lynx, mode):
  forge_outbox.py           -> /var/lib/noobia/tools/forge_say.py              755 (drop-in tool)
  live_contacts.py          -> /usr/local/lib/noobia/forge_talk/live_contacts.py 755
  lynx-live-contacts.initd  -> /etc/init.d/lynx-live-contacts                  755
  lynx-AGENTS-forge-talk.md -> appended once to /etc/noobia/AGENTS.md          (backup *.bak-gwyn-forgetalk, mode kept 600)
Service: rc-update add lynx-live-contacts default; rc-service lynx-live-contacts start.
Disable: rc-service lynx-live-contacts stop; rc-update del lynx-live-contacts default.
Also rebuilds /var/lib/noobia/memory/EFFECTIVE_AGENT.md (what her agent reads; backup *.bak-gwyn-forgetalk).
Rollback: stop + del the service, remove the three files, restore AGENTS.md and EFFECTIVE_AGENT.md from the backups.
Attendance: none (no reboot, no restart of other services, no physical action).
"""

from __future__ import annotations

import hashlib
import os
from pathlib import Path
import shlex
import subprocess
import sys

HERE = Path(__file__).resolve().parent
NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path.insert(0, str(NOOBIA / "lynx/tools"))
from lynx_wifi_v19_contact import ssh_command  # noqa: E402

FILES = [("forge_outbox.py", "/var/lib/noobia/tools/forge_say.py"),
         ("live_contacts.py", "/usr/local/lib/noobia/forge_talk/live_contacts.py"),
         ("lynx-live-contacts.initd", "/etc/init.d/lynx-live-contacts")]
AGENTS = "/etc/noobia/AGENTS.md"
BACKUP = AGENTS + ".bak-gwyn-forgetalk"
MARK = "Forge talk: you can talk to the other Noobs yourself."
# Her agent reads EFFECTIVE_AGENT.md (AGENTS.md + life story), rebuilt only at the daily rollover:
# rebuild it now from the same pieces, without inference, and only if the paragraph is the one change.
REBUILD = r"""
import json, sys, shutil
sys.path[:0] = ["/usr/local/lib/noobia"]
from autonomy.memory import boot, consolidate
cfg = boot.memory_config(json.load(open(boot.DEFAULT_PROFILE)))
store = consolidate.DbStore(cfg["memory_db"]) if cfg.get("memory_db") else consolidate.Store(cfg["notes_db"], cfg["life_story"])
new = boot.effective_description(cfg, store.read()["state"])
old = open(cfg["effective"]).read()
mark = "Forge talk: you can talk to the other Noobs yourself."
if mark in old:
    print("effective: already current")
else:
    i = new.find(mark); j = new.find("\n", i)
    if i >= 0 and (new[:i].rstrip("\n") + new[j:]).strip() == old.strip():
        shutil.copy2(cfg["effective"], cfg["effective"] + ".bak-gwyn-forgetalk")
        boot._atomic_write(cfg["effective"], new)
        print("effective: rebuilt")
    else:
        print("effective: NOT rebuilt (other differences); it updates at the next daily rollover")
"""


def remote(command: str, data: bytes | None = None, timeout: int = 40) -> subprocess.CompletedProcess:
    argv = ssh_command(os.environ.get("LYNX_IP", "192.168.100.107"), command)
    argv[-2:-2] = ["-p", "2222"]
    return subprocess.run(argv, input=data, capture_output=True, timeout=timeout)


def out(run) -> str:
    return (run.stdout + run.stderr).decode(errors="replace").strip()


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def preflight() -> bool:
    run = remote("python3 -c \"import sys; sys.path.insert(0,'/usr/local/lib/noobia/autonomy'); import contacts; "
                 "print('book', len(contacts.read()['inhabitants']))\"; test -d /var/lib/noobia/tools && echo tools-dir; "
                 "test -f /etc/noobia/AGENTS.md && echo agents-md; command -v supervise-daemon >/dev/null && echo supervisor; "
                 f"grep -c '{MARK}' {AGENTS} || true")
    print(out(run))
    text = out(run)
    return all(k in text for k in ("book ", "tools-dir", "agents-md", "supervisor"))


def install() -> int:
    if not preflight():
        print("preflight failed; nothing installed")
        return 2
    for src, dst in FILES:
        q = shlex.quote(dst)
        run = remote(f"mkdir -p $(dirname {q}) && cat > {q}.new && chmod 755 {q}.new && mv {q}.new {q} && sha256sum {q}",
                     (HERE / src).read_bytes())
        ok = run.returncode == 0 and sha(HERE / src) in out(run)
        print(("ok   " if ok else "FAIL ") + out(run))
        if not ok:
            return 1
    para = (HERE / "lynx-AGENTS-forge-talk.md").read_bytes()
    run = remote(f"grep -q '{MARK}' {AGENTS} && echo already || {{ [ -f {BACKUP} ] || cp -p {AGENTS} {BACKUP}; "
                 f"printf '\\n' >> {AGENTS}; cat >> {AGENTS}; chmod 600 {AGENTS}; echo appended; }}", para)
    print("AGENTS.md:", out(run))
    print(out(remote("python3 -", REBUILD.encode())))
    run = remote("rc-update add lynx-live-contacts default >/dev/null 2>&1; rc-service lynx-live-contacts restart 2>&1 | tail -2")
    print("service:", out(run))
    return verify()


def verify() -> int:
    run = remote("sleep 8; rc-service lynx-live-contacts status; ls -l /var/lib/noobia/forge-talk/contacts.json; "
                 "echo '{\"action\":\"who\"}' | python3 /var/lib/noobia/tools/forge_say.py | head -c 600; echo; "
                 f"grep -c '{MARK}' {AGENTS}; tail -3 /var/log/lynx-live-contacts.log 2>/dev/null", timeout=60)
    text = out(run)
    print(text)
    good = "started" in text and "contacts.json" in text and '"seen_from": "Lynx"' in text
    print("VERIFY", "PASS" if good else "FAIL")
    return 0 if good else 1


def rollback() -> int:
    files = " ".join(shlex.quote(d) for _, d in FILES)
    run = remote("rc-service lynx-live-contacts stop 2>/dev/null; rc-update del lynx-live-contacts default 2>/dev/null; "
                 f"rm -f {files}; [ -f {BACKUP} ] && cp -p {BACKUP} {AGENTS} && echo agents-restored; "
                 "e=/var/lib/noobia/memory/EFFECTIVE_AGENT.md; [ -f $e.bak-gwyn-forgetalk ] && cp -p $e.bak-gwyn-forgetalk $e && echo effective-restored; "
                 "echo rolled-back")
    print(out(run))
    return 0 if "rolled-back" in out(run) else 1


if __name__ == "__main__":
    action = sys.argv[1] if len(sys.argv) > 1 else "preflight"
    sys.exit({"preflight": lambda: 0 if preflight() else 2, "install": install,
              "verify": verify, "rollback": rollback}[action]())
