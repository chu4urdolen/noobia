#!/usr/bin/env python3
"""Packet LNX-H4: Lynx's agent is the common Noob agent (agent code in common, her words in noob.json).

Run from Nexus (/noobia). Bounded, printed, nothing reboots, no service restarts: her
worker starts the agent fresh for every job, so the next job runs the new code.
See INSTALL-PACKET-LNX-H4-AGENT.md and common/autonomy/HARNESS.md.

    install_h4.py preflight   read-only: pinned starting hashes; her new settings load on Lynx
    install_h4.py install     back up; common agent + noob.py; her agent section into noob.json; then,
                              between two jobs, her conversation into memory.db and the wrapper in place;
                              retire brain.json and brain_config.py (renamed)
    install_h4.py finish      only the switch (resumes an install that stopped there)
    install_h4.py verify      hashes; settings on Lynx; then waits (up to 30 min) for a real job on the new agent
    install_h4.py rollback    old agent, noob.json, brain.json and brain_config.py back; her conversation
                              (including turns made meanwhile) written back to conversation.json
"""

from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path.insert(0, str(NOOBIA / "lynx/tools"))
sys.path.insert(0, str(NOOBIA / "common/autonomy"))
from lynx_wifi_v19_contact import ssh_command  # noqa: E402
import contacts  # noqa: E402

LIB = "/usr/local/lib/noobia/autonomy"
BIN = "/usr/local/bin/lynx-agent"
NOOB_JSON = "/etc/noobia/noob.json"
CONVERSATION = "/var/lib/lynx-agent/memory/conversation.json"
MEMORY_DB = "/var/lib/noobia/memory/memory.db"
SUFFIX = ".bak-gwyn-h4"
RETIRED = ".retired-h4"
SECTION = NOOBIA / "lynx/autonomy/noob-agent.json"

# Lynx as of 2026-12-02 ~14:15 (LNX-H3 installed; Banshee's anti-repetition lynx-agent); preflight refuses anything else.
BEFORE = {
    BIN: "93e411918802",
    f"{LIB}/noob.py": "f62bf4db0952",
    NOOB_JSON: "d3d25de224e2",
    "/etc/lynx/brain.json": "",
    "/usr/local/lib/noobia/brain_config.py": "19b7766280b4",
}
FILES = [  # (source, target, mode); the wrapper goes in last, between two jobs
    (NOOBIA / "common/autonomy/agent/agent.py", f"{LIB}/agent/agent.py", "0644"),
    (NOOBIA / "common/autonomy/noob.py", f"{LIB}/noob.py", "0644"),
    (NOOBIA / "lynx/tools/agent/lynx_agent.py", BIN, "0755"),
]
RETIRE = ["/etc/lynx/brain.json", "/usr/local/lib/noobia/brain_config.py"]
# sha256 of the old agent's in-code INSTRUCTIONS (lynx_agent.py at c4d86e4^): her AGENTS.md body must equal it,
# because the new agent falls back to AGENTS.md where the old one fell back to that text (Dushich #692).
OLD_INSTRUCTIONS = "8f1758598c0c9483"
SAME_WORDS = ("import hashlib; t = open('/etc/noobia/AGENTS.md').read().strip(); body = t.split(chr(10), 1)[1].strip(); "
              "print('AGENTS.md body = old built-in instructions:', 'SAME' if hashlib.sha256(body.encode()).hexdigest()"
              f".startswith('{OLD_INSTRUCTIONS}') else 'DIFFERENT')")
PY = "cd /usr/local/lib/noobia && python3 -c"
RUNNING = "ps -o args | grep -c '[p]ython3 /usr/local/bin/lynx-agent --stdin'"  # agent jobs only, not lynx-agent-worker
SHOW = ("import json, sys; sys.argv[0] = '/usr/local/lib/noobia/autonomy/agent/agent.py'; "
        "sys.path.insert(0, '/usr/local/lib/noobia/autonomy/agent'); import agent as a; s = a.settings(); "
        "c = a.Catalog(); e = c.entries(); print('name', s.name, 'audit', s.audit, 'broker', s.broker); "
        "print('brain', [(b['tier'], b['base_url'], b['model'], bool(b['key_path'])) for b in s.backends]); "
        "print('tools', len(e), 'sense tools present', len(s.sense_tools & set(e)), 'of', len(s.sense_tools), "
        "'dropins', sorted(c.dropin_names())); "
        "print('instructions', len(a.effective_instructions()), 'chars, life story' if 'Life so far' in a.effective_instructions() else 'chars'); "
        "print('backend now', a.backend()[3]); conv = a.load_conversation(); "
        "print('conversation', len(conv['turns']), 'turns, summary', len(conv['summary']), 'chars, from', 'memory.db' if a._store() else 'FILE')")


def remote(command: str, data: bytes | None = None, timeout: float = 90.0) -> str:
    argv = ssh_command(contacts.get("Lynx")["ip"], command)
    argv[-2:-2] = ["-p", "2222"]
    result = subprocess.run(argv, input=data, capture_output=True, timeout=timeout, check=False)
    out = result.stdout.decode(errors="replace")
    if result.returncode != 0:
        raise SystemExit(f"FAILED on Lynx (exit {result.returncode}): {command[:140]}\n{out}{result.stderr.decode(errors='replace')}")
    return out


def sha(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def remote_hashes(paths) -> dict:
    out = remote("sha256sum " + " ".join(paths) + " 2>/dev/null; true")
    return {line.split()[1]: line.split()[0] for line in out.splitlines() if len(line.split()) == 2}


def merged_noob_json() -> str:
    """Her live noob.json with the agent section merged in (dicts merged one level, never replacing services)."""
    live = json.loads(remote(f"cat {NOOB_JSON}"))
    section = {k: v for k, v in json.loads(SECTION.read_text()).items() if not k.startswith("_")}
    for key, value in section.items():
        live[key] = {**live[key], **value} if isinstance(value, dict) and isinstance(live.get(key), dict) else value
    if live.get("version") != 2:
        raise SystemExit("noob.json on Lynx is not version 2")
    return json.dumps(live, indent=2) + "\n"


def preflight() -> int:
    found = remote_hashes(BEFORE)
    ok = True
    for path, want in BEFORE.items():
        good = path in found and found[path].startswith(want)
        ok &= good
        print(f"{path}: {'ok' if good else 'DIFFERS ' + found.get(path, 'missing')[:12]}")
    words = remote(f"python3 -c {json.dumps(SAME_WORDS)}").strip()
    print(words)
    ok &= words.endswith("SAME")
    print("noob.json after merge:", len(merged_noob_json()), "bytes (agent section, cloud_model, keys, paths.power_mode)")
    print(remote(f"{RUNNING} | sed 's/^/agent jobs running now: /'; rc-service lynx-agent-worker status | tail -1; "
                 f"test -d {LIB}/agent && echo '{LIB}/agent EXISTS' || echo 'no {LIB}/agent yet'").strip())
    print("preflight:", "PASS" if ok else "STOP: Lynx is not at the reviewed starting point")
    return 0 if ok else 1


def copy(source: Path, target: str, mode: str, data: bytes | None = None, final: bool = True) -> None:
    move = f" && mv {target}.new {target}" if final else ""
    remote(f"set -e; cat > {target}.new && chmod {mode} {target}.new && chown root:root {target}.new{move}",
           data=data if data is not None else source.read_bytes())
    print(f"{'installed' if final else 'staged'} {target} ({mode})")


def install() -> int:
    if preflight() != 0:
        return 1
    merged = merged_noob_json()
    remote(" && ".join(f"cp -p {p} {p}{SUFFIX}" for p in (BIN, f"{LIB}/noob.py", NOOB_JSON, CONVERSATION)))
    print("backed up lynx-agent, noob.py, noob.json, conversation.json as *" + SUFFIX)
    remote(f"mkdir -p {LIB}/agent && chmod 0755 {LIB}/agent")
    for source, target, mode in FILES[:2]:
        copy(source, target, mode)
    copy(None, NOOB_JSON, "0644", data=merged.encode())
    print(remote(f"{PY} {json.dumps(SHOW)}", timeout=60).strip())
    copy(*FILES[2], final=False)
    return finish()


def finish() -> int:
    """The switch, on its own: also resumes an install that stopped there (staged lynx-agent.new)."""
    staged = remote_hashes([f"{BIN}.new"]).get(f"{BIN}.new")
    if staged != sha(FILES[2][0]):
        print(f"STOP: {BIN}.new is not the reviewed wrapper ({(staged or 'missing')[:12]})")
        return 1
    # Between two jobs: her latest conversation into memory.db, then the new agent in place.
    switch = ("for i in $(seq 1 300); do [ \"$(" + RUNNING + ")\" = 0 ] && break; sleep 1; done; "
              f"[ \"$({RUNNING})\" = 0 ] || {{ echo 'an agent job is still running after 5 min'; exit 3; }}; "
              "touch /run/lynx-h4-switch; "   # before the copy: any later write to conversation.json is newer
              f"cd /usr/local/lib/noobia && python3 -c \"import json; from autonomy.memory.store import MemoryStore; "
              f"MemoryStore('{MEMORY_DB}').set_conversation(json.load(open('{CONVERSATION}'))); print('conversation copied into memory.db')\" "
              f"|| {{ echo 'conversation copy FAILED: old agent left in place'; exit 4; }}; "
              f"mv {BIN}.new {BIN} || exit 5; echo 'new agent in place'; "
              # Dushich #692: no lock between the check and the copy. If an old-agent job started in that
              # instant and wrote conversation.json afterwards, say so (its one turn is then only in the file).
              "for i in $(seq 1 200); do [ \"$(" + RUNNING + ")\" = 0 ] && break; sleep 1; done; "
              f"if [ {CONVERSATION} -nt /run/lynx-h4-switch ]; then echo 'WARNING: an old-agent turn landed in conversation.json "
              "after the copy (one turn not in memory.db)'; else echo 'no turn missed'; fi; rm -f /run/lynx-h4-switch")
    print(remote(switch, timeout=560).strip())
    remote(" && ".join(f"mv {p} {p}{RETIRED}" for p in RETIRE))
    print("retired (renamed):", ", ".join(f"{p}{RETIRED}" for p in RETIRE))
    print("install: done (no restart needed: the next job runs the new agent); run verify")
    return 0


def verify(wait_s: int = 1800) -> int:
    want = {target: sha(source) for source, target, _ in FILES}
    found = remote_hashes(want)
    ok = True
    for path, digest in want.items():
        good = found.get(path) == digest
        ok &= good
        print(f"{path}: {'ok' if good else 'MISMATCH'}")
    out = remote(f"{PY} {json.dumps(SHOW)}; for p in {' '.join(RETIRE)}; do test -e $p && echo \"STILL THERE $p\" || echo \"retired $p\"; done",
                 timeout=60).strip()
    print(out)
    ok &= "from memory.db" in out and "STILL" not in out and "backend now nexus" in out
    since = time.time()
    print(f"waiting up to {wait_s // 60} min for a real job on the new agent ...")
    check = ("import json, sqlite3, time; "
             f"rows = [json.loads(l) for l in open('/var/log/lynx-agent.jsonl') if l.strip()][-200:]; "
             f"new = [r for r in rows if r.get('time', 0) > {since}]; "
             f"db = sqlite3.connect('file:{MEMORY_DB}?mode=ro', uri=True); "
             "u = db.execute(\"select updated_at from conversation where key='agent'\").fetchone(); "
             "print(json.dumps({'events': [r.get('event') + ':' + str(r.get('kind') or r.get('name') or r.get('ok')) for r in new][:12], "
             f"'memory_updated': bool(u and u[0] > {since})}}))")
    deadline = time.time() + wait_s
    while time.time() < deadline:
        state = json.loads(remote(f"python3 -c {json.dumps(check)}").strip().splitlines()[-1])
        if state["memory_updated"]:
            print("a real job ran:", state["events"], "and her conversation memory in memory.db moved")
            print("verify:", "PASS" if ok else "FAIL")
            return 0 if ok else 1
        time.sleep(30)
    print("no job finished in the window (she may be quiet); static checks:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def rollback() -> int:
    back = (f"cd /usr/local/lib/noobia && python3 -c \"import json; from autonomy.memory.store import MemoryStore; "
            f"c = MemoryStore('{MEMORY_DB}').conversation(); c and open('{CONVERSATION}', 'w').write(json.dumps(c)); "
            f"print('conversation written back to conversation.json' if c else 'no conversation in memory.db')\"")
    print(remote(f"test -e {LIB}/agent/agent.py && {back} || true").strip())
    remote(f"rm -f {BIN}.new {NOOB_JSON}.new")   # a staged file, if install stopped at the switch
    restore = " ; ".join(f"if [ -f {p}{SUFFIX} ]; then cp -p {p}{SUFFIX} {p} && echo 'restored {p}'; "
                         f"else echo 'NO BACKUP for {p}: left as is'; fi" for p in (BIN, f"{LIB}/noob.py", NOOB_JSON))
    print(remote(restore).strip())
    print(remote(" ; ".join(f"if [ -e {p}{RETIRED} ] && [ ! -e {p} ]; then mv {p}{RETIRED} {p} && echo 'put back {p}'; fi"
                            for p in RETIRE) + "; true").strip())
    print("the common agent file stays (unused by the old agent); no restart needed")
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("step", choices=("preflight", "install", "finish", "verify", "rollback"))
    ap.add_argument("--wait", type=int, default=1800, help="verify: seconds to wait for a real job")
    args = ap.parse_args()
    if args.step == "verify":
        return verify(args.wait)
    return {"preflight": preflight, "install": install, "finish": finish, "rollback": rollback}[args.step]()


if __name__ == "__main__":
    sys.exit(main())
