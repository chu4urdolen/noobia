#!/usr/bin/env python3
"""Packet LNX-H4b: Lynx's worker, job queue and tool broker are the common ones.

Run from Nexus (/noobia). Bounded, printed, nothing reboots. Two service restarts
(lynx-tool-broker, then lynx-agent-worker between two jobs). See
INSTALL-PACKET-LNX-H4B-WORKER.md and common/autonomy/HARNESS.md.

    install_h4b.py preflight   read-only: pinned starting hashes
    install_h4b.py install     back up; common worker/broker/jobqueue; queue shim in all four places;
                               worker and broker wrappers; merged noob.json (agent.worker, broker paths)
    install_h4b.py restart     lynx-tool-broker, then lynx-agent-worker once no agent job runs
    install_h4b.py verify      hashes; the broker answers a read-only tool; a real job on the new worker
    install_h4b.py rollback    restore every backed-up file, restart both services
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
NOOB_JSON = "/etc/noobia/noob.json"
SUFFIX = ".bak-gwyn-h4b"
SECTION = NOOBIA / "lynx/autonomy/noob-agent.json"
AGENT_DIR = NOOBIA / "common/autonomy/agent"
SHIM = NOOBIA / "lynx/tools/agent/lynx_agent_queue.py"
QUEUES = {  # every lynx_agent_queue.py on Lynx -> its mode after (site-packages was 0777: world-writable code)
    "/usr/local/bin/lynx_agent_queue.py": "0644",
    "/usr/local/lib/noobia/lynx/lynx_agent_queue.py": "0600",
    "/usr/local/share/lynx/agent/lynx_agent_queue.py": "0600",
    "/usr/lib/python3.14/site-packages/lynx_agent_queue.py": "0644",
}
# Lynx as of 2026-12-02 ~16:00 (LNX-H4 installed); preflight refuses anything else.
BEFORE = {
    "/usr/local/bin/lynx-agent-worker": "12650dea9b36",
    "/usr/local/libexec/lynx/lynx-tool-broker": "4dde055f2083",
    "/usr/local/bin/lynx_agent_queue.py": "d95d42d8fe9b",
    "/usr/local/lib/noobia/lynx/lynx_agent_queue.py": "d95d42d8fe9b",
    "/usr/lib/python3.14/site-packages/lynx_agent_queue.py": "d95d42d8fe9b",
    "/usr/local/share/lynx/agent/lynx_agent_queue.py": "1a1413bb7e51",   # an older, stale copy
    NOOB_JSON: "cb7bbcbca535",
}
FILES = [  # (source, target, mode)
    (AGENT_DIR / "jobqueue.py", f"{LIB}/agent/jobqueue.py", "0644"),
    (AGENT_DIR / "worker.py", f"{LIB}/agent/worker.py", "0644"),
    (AGENT_DIR / "broker.py", f"{LIB}/agent/broker.py", "0644"),
    *[(SHIM, target, mode) for target, mode in QUEUES.items()],
    (NOOBIA / "lynx/tools/agent/lynx_agent_worker.py", "/usr/local/bin/lynx-agent-worker", "0755"),
    (NOOBIA / "lynx/tools/agent/lynx_tool_broker.py", "/usr/local/libexec/lynx/lynx-tool-broker", "0755"),
]
RUNNING = "ps -o args | grep -c '[p]ython3 /usr/local/bin/lynx-agent --stdin'"  # agent jobs only
SHOW = ("import sys; sys.path.insert(0, '/usr/local/lib/noobia/autonomy/agent'); import worker as w, broker as b; "
        "s = w.settings(); b.configure(); "
        "print('worker', s.name, 'jobs', s.jobs, 'reply', s.reply_url, 'events', s.events_db, 'ready', bool(s.ready)); "
        "print('command', s.command, 'stop', s.stop_file, 'thought', s.thought_file); "
        "print('broker', b.TOOLS, b.SOCKET, b.LOG, b.GROUP); print('inference ready', w.inference_ready()); "
        "import lynx_agent_queue as q; print('queue shim ->', q.JobQueue.__module__, 'retry' in dir(q.JobQueue))")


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
    live = json.loads(remote(f"cat {NOOB_JSON}"))
    if live.get("version") != 2:
        raise SystemExit("noob.json on Lynx is not version 2")
    section = {k: v for k, v in json.loads(SECTION.read_text()).items() if not k.startswith("_")}
    for key, value in section.items():
        live[key] = {**live[key], **value} if isinstance(value, dict) and isinstance(live.get(key), dict) else value
    return json.dumps(live, indent=2) + "\n"


def preflight() -> int:
    found = remote_hashes(BEFORE)
    ok = True
    for path, want in BEFORE.items():
        good = found.get(path, "").startswith(want)
        ok &= good
        print(f"{path}: {'ok' if good else 'DIFFERS ' + found.get(path, 'missing')[:12]}")
    merged = json.loads(merged_noob_json())
    print("noob.json after merge: agent.worker", sorted(merged["agent"]["worker"]), "broker_group", merged["agent"]["broker_group"])
    print(remote(f"{RUNNING} | sed 's/^/agent jobs running now: /'; rc-service lynx-agent-worker status | tail -1; "
                 "rc-service lynx-tool-broker status | tail -1").strip())
    print("preflight:", "PASS" if ok else "STOP: Lynx is not at the reviewed starting point")
    return 0 if ok else 1


def copy(source: Path | None, target: str, mode: str, data: bytes | None = None) -> None:
    remote(f"set -e; cat > {target}.new && chmod {mode} {target}.new && chown root:root {target}.new && mv {target}.new {target}",
           data=data if data is not None else source.read_bytes())
    print(f"installed {target} ({mode})")


def install() -> int:
    if preflight() != 0:
        return 1
    merged = merged_noob_json()
    remote(" && ".join(f"cp -p {p} {p}{SUFFIX}" for p in BEFORE))
    print("backed up", len(BEFORE), "files as *" + SUFFIX)
    for source, target, mode in FILES:
        copy(source, target, mode)
    copy(None, NOOB_JSON, "0644", data=merged.encode())
    print(remote(f"cd /usr/local/bin && python3 -c {json.dumps(SHOW)}", timeout=60).strip())
    print("install: done (old worker and broker still running; run restart, then verify)")
    return 0


def restart() -> int:
    print(remote("rc-service lynx-tool-broker restart 2>&1 | tail -1; sleep 2; rc-service lynx-tool-broker status | tail -1",
                 timeout=60).strip())
    wait = ("for i in $(seq 1 300); do [ \"$(" + RUNNING + ")\" = 0 ] && break; sleep 1; done; "
            f"[ \"$({RUNNING})\" = 0 ] || {{ echo 'an agent job is still running after 5 min: worker NOT restarted'; exit 3; }}; "
            "rc-service lynx-agent-worker restart 2>&1 | tail -2; sleep 3; rc-service lynx-agent-worker status | tail -1")
    print(remote(wait, timeout=420).strip())
    return 0


def verify(wait_s: int = 1800) -> int:
    want = {target: sha(source) for source, target, _ in FILES}
    found = remote_hashes(want)
    ok = True
    for path, digest in want.items():
        good = found.get(path) == digest
        ok &= good
        print(f"{path}: {'ok' if good else 'MISMATCH'}")
    since = time.time()
    out = remote("ps -o args | grep '[l]ynx-agent-worker\\|[l]ynx-tool-broker' | grep -v grep; "
                 "cd /usr/local/lib/noobia/autonomy/agent && python3 -c \"import broker as b; b.configure(); "
                 "r = b.call('lynx_battery_status', {}); print('broker answers:', r.get('ok'), (r.get('output') or r.get('error') or '')[:60].replace(chr(10), ' '))\"; "
                 f"cd /usr/local/bin && python3 -c {json.dumps(SHOW)}", timeout=60).strip()
    print(out)
    ok &= "broker answers: True" in out and "inference ready True" in out
    print(f"waiting up to {wait_s // 60} min for a real job on the new worker ...")
    deadline = time.time() + wait_s
    check = ("import json, time; rows = []\n"
             "for line in open('/var/log/lynx-agent-worker.log', errors='replace'):\n"
             "    line = line.strip()\n"
             "    if line.startswith('{'):\n"
             "        try: rows.append(json.loads(line))\n"
             "        except ValueError: pass\n"
             "done = [r for r in rows[-400:] if r.get('event') == 'job_finished']\n"
             "print(json.dumps(done[-1] if done else {}))")
    before = remote(f"python3 -c {json.dumps(check)}").strip()
    while time.time() < deadline:
        latest = remote(f"python3 -c {json.dumps(check)}").strip()
        if latest != before and latest != "{}":
            job = json.loads(latest)
            print("a real job finished on the new worker:", {k: job.get(k) for k in ("ok", "event_ids")})
            print("verify:", "PASS" if ok and job.get("ok") else "FAIL")
            return 0 if ok and job.get("ok") else 1
        time.sleep(30)
    print("no job finished in the window (she may be quiet); static checks:", "PASS" if ok else "FAIL")
    return 0 if ok else 1


def rollback() -> int:
    restore = " ; ".join(f"if [ -f {p}{SUFFIX} ]; then cp -p {p}{SUFFIX} {p} && echo 'restored {p}'; "
                         f"else echo 'NO BACKUP for {p}: left as is'; fi" for p in BEFORE)
    print(remote(restore).strip())
    print("the common worker/broker/jobqueue files stay (unused by the old ones)")
    return restart()


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__.split("\n")[0])
    ap.add_argument("step", choices=("preflight", "install", "restart", "verify", "rollback"))
    ap.add_argument("--wait", type=int, default=1800)
    args = ap.parse_args()
    if args.step == "verify":
        return verify(args.wait)
    return {"preflight": preflight, "install": install, "restart": restart, "rollback": rollback}[args.step]()


if __name__ == "__main__":
    sys.exit(main())
