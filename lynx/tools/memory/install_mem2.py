#!/usr/bin/env python3
"""Install packet LNX-MEM2 (INSTALL-PACKET-LNX-MEM2-RECALL.md): Lynx remembers by meaning.

Run from Nexus (/noobia). Bounded, printed, nothing restarts or reboots on Lynx.

    install_mem2.py preflight   read-only: starting hash, nothing staged yet, Nexus serves embeddings to Lynx
    install_mem2.py install     back up note_tool.py, copy the four files with exact modes, embed her memories
    install_mem2.py verify      hashes, vectors == items, recall_memory answers by meaning
    install_mem2.py rollback    restore note_tool.py, remove semantic.py and the tool (vectors: --drop-vectors)
"""

from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sys

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
sys.path.insert(0, str(Path(__file__).resolve().parent))
from install_h2 import remote, sha  # noqa: E402  (the SSH helper every memory packet uses)

LIB = "/usr/local/lib/noobia/autonomy/memory"
TOOLS = "/usr/local/share/lynx/agent-tools"
BACKUP = f"{LIB}/note_tool.py.pre-mem2"
NOTE_TOOL_BEFORE = "ed68d4c9df8692dc8fbe67eb8f6820b1a3e716"  # prefix of the H2 note tool
FILES = [  # (source, target, mode)
    (NOOBIA / "common/autonomy/memory/semantic.py", f"{LIB}/semantic.py", "0644"),
    (NOOBIA / "common/autonomy/memory/note_tool.py", f"{LIB}/note_tool.py", "0644"),
    (NOOBIA / "lynx/tools/memory/recall_memory.json", f"{TOOLS}/recall_memory.json", "0644"),
    (NOOBIA / "lynx/tools/memory/recall_memory.sh", f"{TOOLS}/recall_memory.sh", "0755"),
]
SEMANTIC = "cd /usr/local/lib/noobia && python3 -m autonomy.memory.semantic"
PROBE = ("K=$(cat /etc/lynx/nexus-inference.key) && wget -q -T 15 -O- --header \"Authorization: Bearer $K\" "
         "--header 'Content-Type: application/json' "
         "--post-data '{\"model\":\"qwen3-embedding:0.6b\",\"input\":[\"probe\"]}' "
         "http://192.168.100.106:8080/v1/embeddings | head -c 30")


def preflight() -> int:
    ok = True
    now = remote(f"sha256sum {LIB}/note_tool.py").split()[0]
    print(f"note_tool.py {now[:16]}  (expected {NOTE_TOOL_BEFORE[:16]})")
    ok &= now.startswith(NOTE_TOOL_BEFORE)
    staged = remote(f"for f in {LIB}/semantic.py {TOOLS}/recall_memory.json {TOOLS}/recall_memory.sh {BACKUP}; "
                    "do test -e $f && echo $f; done; true").split()
    print("already present:", staged or "nothing")
    ok &= not staged
    probe = remote(f"{PROBE}; true", timeout=30)
    print("embeddings from Lynx:", probe.strip() or "NO ANSWER (Part 1, the proxy restart, is not done)")
    ok &= '"embedding"' in probe or '"object"' in probe
    for source, _, _ in FILES:
        print(f"source {source.name} {sha(source)[:16]}")
    print("PREFLIGHT", "OK" if ok else "FAILED")
    return 0 if ok else 1


def install() -> int:
    if preflight() != 0:
        return 1
    remote(f"cp -p {LIB}/note_tool.py {BACKUP}")
    print(f"backed up note_tool.py as {BACKUP}")
    for source, target, mode in FILES:
        remote(f"set -e; cat > {target}.new && chmod {mode} {target}.new && chown root:root {target}.new "
               f"&& mv {target}.new {target}", data=source.read_bytes())
        print(f"installed {target} ({mode})")
    print("embedding her notes and journal:", remote(f"{SEMANTIC} backfill", timeout=180).strip())
    return verify()


def verify() -> int:
    ok = True
    for source, target, mode in FILES:
        line = remote(f"stat -c %a {target}; sha256sum {target}").split()
        good = line[1] == sha(source) and line[0] == mode.lstrip("0")
        ok &= good
        print(f"{'ok ' if good else 'BAD'} {target} {line[0]} {line[1][:16]}")
    stats = json.loads(remote(f"{SEMANTIC} stats", timeout=60))
    print("stats:", stats)
    ok &= stats.get("ok") is True and stats.get("vectors") == stats.get("items")
    answer = remote(f"echo '{{\"query\":\"Tom\"}}' | {TOOLS}/recall_memory.sh", timeout=60)
    reply = json.loads(answer)
    print("recall_memory 'Tom':", reply.get("mode"), f"{len(reply.get('results', []))} memories")
    ok &= reply.get("ok") is True and reply.get("mode") == "meaning"
    print("VERIFY", "OK" if ok else "FAILED")
    return 0 if ok else 1


def rollback(drop_vectors: bool) -> int:
    remote(f"test -e {BACKUP} && mv {BACKUP} {LIB}/note_tool.py; "
           f"rm -f {LIB}/semantic.py {TOOLS}/recall_memory.json {TOOLS}/recall_memory.sh; true")
    print("note_tool.py restored; semantic.py and recall_memory removed")
    if drop_vectors:
        remote("python3 -c \"import sqlite3; db = sqlite3.connect('/var/lib/noobia/memory/memory.db'); "
               "db.execute('DROP TABLE IF EXISTS memory_vectors'); db.commit()\"")
        print("memory_vectors dropped (her notes and journal untouched)")
    print("now:", remote(f"sha256sum {LIB}/note_tool.py").split()[0][:16])
    return 0


def main() -> int:
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("step", choices=["preflight", "install", "verify", "rollback"])
    ap.add_argument("--drop-vectors", action="store_true", help="rollback: also drop the memory_vectors table")
    a = ap.parse_args()
    if a.step == "rollback":
        return rollback(a.drop_vectors)
    return {"preflight": preflight, "install": install, "verify": verify}[a.step]()


if __name__ == "__main__":
    sys.exit(main())
