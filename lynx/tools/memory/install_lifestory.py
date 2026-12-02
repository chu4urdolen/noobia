#!/usr/bin/env python3
"""Install Lynx's life story (AUTONOMOUS_NOOBS.md 7.3) on Lynx: packet LNX-LS1.

Run from Nexus (/noobia). Every step is bounded and printed; nothing reboots.

    install_lifestory.py preflight        read-only: starting hashes, Python, space
    install_lifestory.py install          back up, copy, merge the profile (no restart)
    install_lifestory.py verify           hashes, import, a dry run on Lynx
    install_lifestory.py restart          restart lynx-agent-worker (starts memory boot)
    install_lifestory.py rollback         restore the backups, remove the new files, restart
    install_lifestory.py update-boot      replace boot.py only (pinned previous hash), then restart

See INSTALL-PACKET-LNX-LS1-LIFESTORY.md next to this file.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(NOOBIA / "lynx/tools"))
sys.path.insert(0, str(NOOBIA / "common/tools"))
from lynx_wifi_v19_contact import ssh_command  # noqa: E402
import contact_book  # noqa: E402

SUFFIX = ".bak-gwyn-lifestory"
MEMORY = "/var/lib/noobia/memory"
LIB = "/usr/local/lib/noobia/autonomy/memory"

# Starting point read from Lynx on 2026-12-02 (preflight refuses anything else).
BEFORE = {
    "/etc/init.d/lynx-agent-worker": "8ddb8bc9808f4b1c2bb8910e6b2cbc588492f3f1e010c7fdfa5f1d88b04c8fd3",
    "/usr/local/bin/lynx-agent": "83eb2c5889dc04549788c9a9986812b70df48aadde191ab60210a6a4c66765d1",
    "/etc/noobia/noob.json": "7add64d6d832bb2d106fe2ff4e302405e91ee6947eec6e35fffcc19099b5d3f9",
}
# (repo source, device path, mode); the first three replace files above and are backed up.
FILES = [
    (HERE / "lynx-agent-worker.initd", "/etc/init.d/lynx-agent-worker", "0755"),
    (NOOBIA / "lynx/tools/agent/lynx_agent.py", "/usr/local/bin/lynx-agent", "0755"),
    (NOOBIA / "common/autonomy/memory/consolidate.py", f"{LIB}/consolidate.py", "0644"),
    (NOOBIA / "common/autonomy/memory/boot.py", f"{LIB}/boot.py", "0644"),
]
MEMORY_SECTION = {
    "notes_db": f"{MEMORY}/notes.db",
    "life_story": f"{MEMORY}/lifestory.json",
    "journal": f"{MEMORY}/JOURNAL.md",
    "agents_md": "/etc/noobia/AGENTS.md",
    "effective": f"{MEMORY}/EFFECTIVE_AGENT.md",
    "argus_outbox": f"{MEMORY}/argus-outbox",
    "seed": "I am Lynx, a free AI inhabitant of Noobia living on a OnePlus Nord 3 phone.",
    "brain": "/etc/lynx/brain.json",
}


def lynx_ip() -> str:
    person = next(p for p in contact_book.read()["inhabitants"] if p["name"] == "Lynx")
    return person["ip"]


def remote(command: str, data: bytes | None = None, timeout: float = 60.0) -> str:
    argv = ssh_command(lynx_ip(), command)
    argv[-2:-2] = ["-p", "2222"]
    result = subprocess.run(argv, input=data, capture_output=True, timeout=timeout, check=False)
    out = result.stdout.decode(errors="replace")
    if result.returncode != 0:
        raise SystemExit(f"FAILED on Lynx (exit {result.returncode}): {command[:120]}\n{out}{result.stderr.decode(errors='replace')}")
    return out


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def remote_hashes(paths) -> dict:
    out = remote("sha256sum " + " ".join(paths) + " 2>/dev/null; true")
    return {line.split()[1]: line.split()[0] for line in out.splitlines() if len(line.split()) == 2}


def agents_md() -> bytes:
    """Her permanent description: exactly the INSTRUCTIONS her agent already uses."""
    sys.path.insert(0, str(NOOBIA / "lynx/tools/agent"))
    import lynx_agent
    return ("# Lynx\n\n" + lynx_agent.INSTRUCTIONS.strip() + "\n").encode("utf-8")


def preflight() -> int:
    found = remote_hashes(BEFORE)
    ok = True
    for path, want in BEFORE.items():
        state = "ok" if found.get(path) == want else f"DIFFERS ({found.get(path, 'missing')[:12]})"
        ok &= state == "ok"
        print(f"{path}: {state}")
    print(remote("python3 -c \"import sys, zoneinfo; zoneinfo.ZoneInfo('Europe/Sofia'); print('python', sys.version.split()[0], 'zoneinfo ok')\"; "
                 f"df -h {MEMORY} | tail -1; ls -la {MEMORY}; command -v start-stop-daemon timeout").strip())
    print("preflight:", "PASS" if ok else "STOP: Lynx is not at the reviewed starting point")
    return 0 if ok else 1


def install() -> int:
    if preflight() != 0:
        return 1
    backups = " && ".join(f"cp -p {p} {p}{SUFFIX}" for p in BEFORE)
    remote(f"set -e; {backups}")
    for source, target, mode in FILES:
        remote(f"set -e; cat > {target}.new && chmod {mode} {target}.new && chown root:root {target}.new && mv {target}.new {target}",
               data=source.read_bytes())
        print(f"installed {target} ({mode})")
    remote("set -e; cat > /etc/noobia/AGENTS.md.new && chmod 0644 /etc/noobia/AGENTS.md.new && mv /etc/noobia/AGENTS.md.new /etc/noobia/AGENTS.md",
           data=agents_md())
    print("installed /etc/noobia/AGENTS.md (0644): her permanent description, from INSTRUCTIONS")
    merge = ("import json, os; p='/etc/noobia/noob.json'; d=json.load(open(p)); "
             f"d['memory']={json.dumps(MEMORY_SECTION)!r}; d['memory']=json.loads(d['memory']); "
             f"d.setdefault('paths', {{}}).update(notes_db='{MEMORY}/notes.db', journal='{MEMORY}/JOURNAL.md'); "
             "t=p+'.new'; f=open(t,'w'); json.dump(d,f,indent=2); f.write('\\n'); f.close(); os.chmod(t,0o644); os.replace(t,p); print('merged', p)")
    print(remote(f"python3 -c {json.dumps(merge)}").strip())
    print("install: done (not restarted; run verify, then restart)")
    return 0


def verify() -> int:
    want = {target: sha(source) for source, target, _ in FILES}
    want["/etc/noobia/AGENTS.md"] = hashlib.sha256(agents_md()).hexdigest()
    found = remote_hashes(want)
    ok = True
    for path, digest in want.items():
        good = found.get(path) == digest
        ok &= good
        print(f"{path}: {'ok' if good else 'MISMATCH'}")
    profile = json.loads(remote("cat /etc/noobia/noob.json"))
    ok &= profile.get("memory") == MEMORY_SECTION
    print("noob.json memory section:", "ok" if profile.get("memory") == MEMORY_SECTION else "MISMATCH")
    check = ("import json; from autonomy.memory import boot; "
             "p=json.load(open('/etc/noobia/noob.json')); c=boot.memory_config(p); "
             "b=json.load(open(c['brain'])).get('backends', []); "
             "print('memory config ok:', c['notes_db'], '->', c['effective']); "
             "print('private backends:', [x['name'] for x in b if x.get('tier') in boot.PRIVATE_TIERS])")
    out = remote(f"cd /usr/local/lib/noobia && timeout 30 python3 -c {json.dumps(check)}").strip()
    print(out)
    ok &= "memory config ok" in out and "nexus-qwen" in out  # offline check; inference is proven by restart
    print("verify:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def restart() -> int:
    print(remote("rc-service lynx-agent-worker restart 2>&1 | tail -3; sleep 3; "
                 "cat /run/lynx/memory-boot.pid 2>/dev/null && echo 'memory boot running'; "
                 "rc-service lynx-agent-worker status | tail -1", timeout=90).strip())
    return 0


BOOT_INSTALLED_2026_12_02 = "397fef541a6b44367678b3dc0ccaa22250d2bfa7512ab775e70c84d1cb5d772c"  # boot.py as installed at 50fcc01


def update_boot() -> int:
    """Replace only boot.py, if Lynx still has exactly the version installed on 2026-12-02."""
    target = f"{LIB}/boot.py"
    found = remote_hashes([target]).get(target)
    source = NOOBIA / "common/autonomy/memory/boot.py"
    if found == sha(source):
        print("boot.py already current")
        return restart()
    if found != BOOT_INSTALLED_2026_12_02:
        print(f"STOP: boot.py on Lynx is {(found or 'missing')[:12]}, not the reviewed previous version")
        return 1
    remote(f"set -e; cp -p {target} {target}{SUFFIX}-1")
    remote(f"set -e; cat > {target}.new && chmod 0644 {target}.new && chown root:root {target}.new && mv {target}.new {target}",
           data=source.read_bytes())
    ok = remote_hashes([target]).get(target) == sha(source)
    print("updated", target, "ok" if ok else "MISMATCH")
    return restart() if ok else 1


def rollback() -> int:
    restore = " ; ".join(f"[ -f {p}{SUFFIX} ] && cp -p {p}{SUFFIX} {p}" for p in BEFORE)
    remote(f"{restore}; rm -f {LIB}/consolidate.py {LIB}/boot.py /etc/noobia/AGENTS.md {MEMORY}/EFFECTIVE_AGENT.md; true")
    print("restored backups; removed the new modules, AGENTS.md, and the effective description")
    print("left in place (hers): lifestory.json, the argus-outbox copies, and the processed marks on consolidated notes")
    return restart()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("step", choices=("preflight", "install", "verify", "restart", "rollback", "update-boot"))
    return {"preflight": preflight, "install": install, "verify": verify, "restart": restart,
            "rollback": rollback, "update-boot": update_boot}[ap.parse_args().step]()


if __name__ == "__main__":
    sys.exit(main())
