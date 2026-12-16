#!/usr/bin/env python3
"""Build Iris's root-free Neo autonomy & agent worker packet (Stage I3 / T4).

Packages the shared `common/autonomy` runtime, Iris's sensekit readers
(`iris/senses/readers.py`), `CONTACT-BOOK.md`, provisional `AGENTS.md`,
Iris's `noob.json` v2 config, `forge_say` tool manifest, launchers, and
systemd user units (`iris-agent-worker.service`, `iris-autonomyd.service`)
into a deterministic `packet-apply` stage directory under `/home/iris/`.

Output is a staging tree, never a live install. Requires Dushich review
before installation on Iris's NanoPi. Two-phase activation:
  Phase 1 (T3 consent): start ONLY `iris-agent-worker.service` so Iris can
    receive the invitation (`iris/invitation/README.md`) and answer via
    `forge_say`. `iris-autonomyd.service` stays stopped and disabled.
  Phase 2 (post-consent): ONLY after `forge-say --consent-status Iris
    harness_enrollment` returns `consented: true`, install `iris-agent-tools-v1`
    and enable `iris-autonomyd.service`.
"""

from __future__ import annotations

import argparse
import hashlib
import json
from pathlib import Path

HERE = Path(__file__).resolve().parent
REPO = HERE.parent.parent
COMMON_AUTONOMY = REPO / "common" / "autonomy"
IRIS_READERS = REPO / "iris" / "senses" / "readers.py"
IRIS_ADAPTER = REPO / "iris" / "autonomy" / "iris_adapter.py"
IRIS_PATTERNS = REPO / "iris" / "autonomy" / "patterns.json"
IRIS_AGENTS_MD = REPO / "iris" / "AGENTS.md"
CONTACT_BOOK = REPO / "common" / "CONTACT-BOOK.md"
JOURNAL_TOOL = COMMON_AUTONOMY / "tools" / "journal.py"

PACKET = "iris-harness-v1"
HOME_REL = Path("home/iris")
LIB_REL = HOME_REL / "noobia" / "autonomy"
APP_REL = HOME_REL / "iris-noobia"
SYSTEMD_REL = HOME_REL / ".config" / "systemd" / "user"
DROPIN_REL = Path("var/lib/noobia/tools")


def _noob_config() -> dict:
    """Iris's noob.json v2 targeting root-free /home/iris/iris-noobia/."""
    return {
        "version": 2,
        "name": "iris",
        "timezone": "Europe/Sofia",
        "home": "/home/iris/iris-noobia",
        "agents_md": "/home/iris/iris-noobia/AGENTS.md",
        "model": "qwen3.8-27b",
        "services": {
            "brain": ["Nexus:8080/v1"],
            "aigel": "Nexus:112",
        },
        "keys": {
            "brain": "/home/iris/iris-noobia/keys/brain.key",
        },
        "paths": {
            "jobs": "/home/iris/iris-noobia/jobs",
            "events_db": "/home/iris/iris-noobia/autonomy/events.db",
            "power_mode": "/home/iris/iris-noobia/power-mode",
        },
        "logs": {
            "view": "/home/iris/iris-noobia/autonomy/senses.log",
        },
        "tools": {
            "dir": "/home/iris/iris-noobia/broker-tools",
            "dropin": "/var/lib/noobia/tools",
        },
        "agent": {
            "one_round": False,
            # Iris's chats chain tools (look, say, forge_say); 3 rounds cut 5 of 8 short (Gwyn, 2026-12-13).
            "max_tool_rounds": 6,
            # Tom, 2026-12-13: all of Iris's replies are spoken aloud, through her own voice tool.
            "speak_tool": "iris_say",
            "speak_replies": True,
            "speech_tools": ["iris_say"],
            "audit": "/home/iris/iris-noobia/agent-audit.jsonl",
            "conversation_file": "/home/iris/iris-noobia/memory/conversation.json",
            "broker": "/home/iris/iris-noobia/tool-broker.sock",
            "worker": {
                "command": [
                    "/usr/bin/python3",
                    "/home/iris/noobia/autonomy/agent/agent.py",
                    "--stdin",
                ],
                "stop_file": "/home/iris/iris-noobia/autonomy/disable",
                "thought_file": "/home/iris/iris-noobia/thought.txt",
                "action_ledger": "/home/iris/iris-noobia/autonomy/action_ledger.db",
                "timeout_s": 360.0,
                "max_job_retries": 2,
                "retry_delay_s": 30.0,
                "max_event_attempts": 3,
                "replay_enabled": True,
                "replay_interval_s": 30.0,
            },
        },
        "autonomy": {
            "aigel_enabled": False,
            "adapter": {
                "path": "/home/iris/noobia",
                "spec": "iris_adapter:IrisAdapter",
                "state_dir": "/home/iris/iris-noobia/adapter",
            },
            "ranker": {
                "store_file": "/home/iris/iris-noobia/autonomy/patterns.json",
                "store_capacity": 200,
                "active_capacity": 100,
            },
            "prioritizer": {
                "enabled": True,
                "map_file": "/home/iris/iris-noobia/autonomy/priority_map.json",
                "sources": ["iris_esp", "iris_usb", "iris_neo"],
            },
            "trigger": {
                "window_s": 30,
                "max_lines": 15,
                "max_chunk_lines": 150,
                "max_bytes": 32768,
                "volume_resets_priority": True,
                "uniform_priority": 20,
                "carry_priority": False,
                "priority_mode": "sum",
                "priority_threshold": 20,
            },
            "harness": {
                "heartbeat_s": 300,
                "silence_s": 900,
                "max_per_hour": 30,
                "queue_max": 20,
                "combine": True,
                "async_aigel": False,
            },
            "kill_switch": "/home/iris/iris-noobia/autonomy/disable",
            "interval_s": 1.0,
        },
        "senses": ["iris_env", "iris_sound", "iris_link"],
    }


def _forge_say_tool_manifest() -> dict:
    return {
        "name": "forge_say",
        "description": (
            "Send a message to another Noob (Noob, Aria, Banshee, Gwyn, Dushich, Lynx, Argus) "
            "or record a formal consent decision (action='consent', decision='grant|refuse|revoke|question', "
            "scope='harness_enrollment|...', statement='...')."
        ),
        "inputSchema": {
            "type": "object",
            "properties": {
                "action": {"type": "string", "enum": ["say", "consent"]},
                "to": {"type": "string"},
                "message": {"type": "string"},
                "decision": {"type": "string", "enum": ["grant", "refuse", "revoke", "question"]},
                "scope": {"type": "string"},
                "statement": {"type": "string"},
                "in_reply_to": {"type": "string"},
                "notify": {"type": "string"},
            },
        },
        "timeout": 15,
    }


def _forge_say_tool_wrapper() -> str:
    return (
        "#!/bin/sh\n"
        "export FORGE_TALK_DIR=/home/iris/.local/state/noobia/forge-talk\n"
        "exec /usr/bin/python3 /home/iris/iris-noobia/tools/forge_say.py\n"
    )


def _worker_launcher() -> str:
    return (
        "#!/usr/bin/env python3\n"
        "\"\"\"Iris's agent worker launcher (shared common/autonomy/agent/worker.py).\"\"\"\n"
        "import os\n"
        "import runpy\n"
        "import sys\n"
        "os.environ.setdefault('NOOB_CONFIG', '/home/iris/iris-noobia/noob.json')\n"
        "os.environ.setdefault('NOOBIA_CONTACT_BOOK', '/home/iris/iris-noobia/CONTACT-BOOK.md')\n"
        "sys.path.insert(0, '/home/iris/noobia')\n"
        "sys.path.insert(0, '/home/iris/noobia/autonomy')\n"
        "WORKER = '/home/iris/noobia/autonomy/agent/worker.py'\n"
        "sys.argv[0] = WORKER\n"
        "runpy.run_path(WORKER, run_name='__main__')\n"
    )


def _autonomyd_launcher() -> str:
    return (
        "#!/usr/bin/env python3\n"
        "\"\"\"Iris's autonomyd launcher (shared common/autonomy/autonomyd.py).\"\"\"\n"
        "import os\n"
        "import runpy\n"
        "import sys\n"
        "os.environ.setdefault('NOOB_CONFIG', '/home/iris/iris-noobia/noob.json')\n"
        "os.environ.setdefault('NOOBIA_CONTACT_BOOK', '/home/iris/iris-noobia/CONTACT-BOOK.md')\n"
        "sys.path.insert(0, '/home/iris/noobia')\n"
        "sys.path.insert(0, '/home/iris/noobia/autonomy')\n"
        "DAEMON = '/home/iris/noobia/autonomy/autonomyd.py'\n"
        "sys.argv[0] = DAEMON\n"
        "runpy.run_path(DAEMON, run_name='__main__')\n"
    )


def _senses_launcher() -> str:
    return (
        "#!/usr/bin/env python3\n"
        "\"\"\"Iris's read-only sensekit loop (broker socket -> autonomy/senses.log).\"\"\"\n"
        "from pathlib import Path\n"
        "import signal\n"
        "import sys\n"
        "import time\n"
        "sys.path.insert(0, '/home/iris/noobia')\n"
        "sys.path.insert(0, '/home/iris/noobia/autonomy')\n"
        "import sense as sense_lib\n"
        "from iris_readers import NrpBrokerClient, build_iris_scheduler\n"
        "\n"
        "VIEW = Path('/home/iris/iris-noobia/autonomy/senses.log')\n"
        "STATE = Path('/home/iris/iris-noobia/autonomy/sense-state')\n"
        "SOCK = '/var/lib/noobia/iris/nrp.sock'\n"
        "MAX_BYTES = 4 * 1024 * 1024\n"
        "\n"
        "class _FileSense:\n"
        "    def emit(self, priority, sense, event, fields=None, text=''):\n"
        "        line = sense_lib.format_line(priority, sense, event, fields or {}, text)\n"
        "        VIEW.parent.mkdir(parents=True, exist_ok=True)\n"
        "        if VIEW.exists() and VIEW.stat().st_size > MAX_BYTES:\n"
        "            VIEW.write_text('', encoding='utf-8')\n"
        "        with VIEW.open('a', encoding='utf-8') as fh:\n"
        "            fh.write('noobia-sense: ' + line + '\\n')   # the view reader keeps only tagged lines\n"
        "        return line\n"
        "\n"
        "def main():\n"
        "    stop = []\n"
        "    signal.signal(signal.SIGTERM, lambda *_: stop.append(1))\n"
        "    signal.signal(signal.SIGINT, lambda *_: stop.append(1))\n"
        "    STATE.mkdir(parents=True, exist_ok=True)\n"
        "    VIEW.parent.mkdir(parents=True, exist_ok=True)\n"
        "    VIEW.touch(exist_ok=True)\n"
        "    sched = build_iris_scheduler(\n"
        "        NrpBrokerClient(socket_path=SOCK),\n"
        "        sense_mod=_FileSense(),\n"
        "        state_dir=STATE,\n"
        "    )\n"
        "    while not stop:\n"
        "        try:\n"
        "            sched.step()\n"
        "        except Exception as exc:\n"
        "            print(f'iris-senses error: {exc}', file=sys.stderr, flush=True)\n"
        "        time.sleep(1.0)\n"
        "\n"
        "if __name__ == '__main__':\n"
        "    main()\n"
    )


def _senses_unit() -> str:
    return (
        "[Unit]\n"
        "Description=Iris Sensekit Readers (broker socket -> autonomy/senses.log)\n"
        "After=network-online.target\n"
        "ConditionPathExists=!/home/iris/iris-noobia/autonomy/disable\n\n"
        "[Service]\n"
        "Type=simple\n"
        "WorkingDirectory=/home/iris/iris-noobia\n"
        "Environment=PYTHONPATH=/home/iris/noobia:/home/iris/noobia/autonomy\n"
        "ExecStart=/usr/bin/python3 /home/iris/iris-noobia/bin/iris-senses\n"
        "Restart=on-failure\n"
        "RestartSec=15\n"
        "MemoryHigh=48M\n"
        "MemoryMax=64M\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def _worker_unit() -> str:
    return (
        "[Unit]\n"
        "Description=Iris Agent Worker (shared common/autonomy)\n"
        "After=network-online.target\n"
        "ConditionPathExists=!/home/iris/iris-noobia/autonomy/disable\n\n"
        "[Service]\n"
        "Type=simple\n"
        "WorkingDirectory=/home/iris/iris-noobia\n"
        "Environment=NOOB_CONFIG=/home/iris/iris-noobia/noob.json\n"
        "Environment=NOOBIA_CONTACT_BOOK=/home/iris/iris-noobia/CONTACT-BOOK.md\n"
        "Environment=PYTHONPATH=/home/iris/noobia:/home/iris/noobia/autonomy\n"
        "ExecStart=/usr/bin/python3 /home/iris/iris-noobia/bin/iris-agent-worker\n"
        "Restart=on-failure\n"
        "RestartSec=15\n"
        "MemoryHigh=96M\n"
        "MemoryMax=128M\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def _autonomyd_unit() -> str:
    return (
        "[Unit]\n"
        "Description=Iris Autonomy Daemon (enable ONLY after T3 harness_enrollment consent)\n"
        "After=network-online.target iris-agent-worker.service\n"
        "ConditionPathExists=!/home/iris/iris-noobia/autonomy/disable\n\n"
        "[Service]\n"
        "Type=simple\n"
        "WorkingDirectory=/home/iris/iris-noobia\n"
        "Environment=NOOB_CONFIG=/home/iris/iris-noobia/noob.json\n"
        "Environment=NOOBIA_CONTACT_BOOK=/home/iris/iris-noobia/CONTACT-BOOK.md\n"
        "Environment=PYTHONPATH=/home/iris/noobia:/home/iris/noobia/autonomy\n"
        "ExecStart=/usr/bin/python3 /home/iris/iris-noobia/bin/iris-autonomyd\n"
        "Restart=on-failure\n"
        "RestartSec=15\n"
        "MemoryHigh=64M\n"
        "MemoryMax=96M\n\n"
        "[Install]\n"
        "WantedBy=default.target\n"
    )


def _collect_runtime_files() -> dict[str, tuple[bytes, str]]:
    files: dict[str, tuple[bytes, str]] = {}
    # Shared common/autonomy top-level Python modules (skip tests)
    for src in sorted(COMMON_AUTONOMY.glob("*.py")):
        if src.name.startswith("test_"):
            continue
        files[str(LIB_REL / src.name)] = (src.read_bytes(), "0644")
    # Ensure autonomy is a package
    if str(LIB_REL / "__init__.py") not in files:
        files[str(LIB_REL / "__init__.py")] = (b"", "0644")
    # Shared common/autonomy subpackages needed at runtime (skip tests)
    for sub in ("agent", "memory", "sensekit", "senses", "reflex"):
        sub_dir = COMMON_AUTONOMY / sub
        if not sub_dir.is_dir():
            continue
        for src in sorted(sub_dir.glob("*.py")):
            if src.name.startswith("test_"):
                continue
            files[str(LIB_REL / sub / src.name)] = (src.read_bytes(), "0644")
        if str(LIB_REL / sub / "__init__.py") not in files:
            files[str(LIB_REL / sub / "__init__.py")] = (b"", "0644")
    # Allow both `import autonomy.*` and `import common.autonomy.*` to resolve cleanly
    files[str(HOME_REL / "noobia" / "common" / "__init__.py")] = (
        b"from pathlib import Path\n__path__ = [str(Path(__file__).resolve().parent.parent)]\n",
        "0644",
    )
    # Iris-specific sensekit readers (T1), adapter, and starter patterns
    files[str(HOME_REL / "noobia" / "iris_readers.py")] = (IRIS_READERS.read_bytes(), "0644")
    files[str(HOME_REL / "noobia" / "iris_adapter.py")] = (IRIS_ADAPTER.read_bytes(), "0644")
    files[str(APP_REL / "autonomy" / "patterns.json")] = (IRIS_PATTERNS.read_bytes(), "0644")
    # Her journal tool, beside the journal_db.py it uses (first installed by iris-journal-v1)
    files[str(DROPIN_REL / "journal.py")] = (JOURNAL_TOOL.read_bytes(), "0755")
    # Contact book copy for Nexus:8080 resolution
    files[str(APP_REL / "CONTACT-BOOK.md")] = (CONTACT_BOOK.read_bytes(), "0644")
    # Provisional AGENTS.md (clearly provisional until Iris revises via T3)
    files[str(APP_REL / "AGENTS.md")] = (IRIS_AGENTS_MD.read_bytes(), "0644")
    # Iris noob.json v2
    files[str(APP_REL / "noob.json")] = (
        (json.dumps(_noob_config(), indent=2) + "\n").encode("utf-8"),
        "0644",
    )
    # Launchers
    files[str(APP_REL / "bin" / "iris-agent-worker")] = (
        _worker_launcher().encode("utf-8"),
        "0755",
    )
    files[str(APP_REL / "bin" / "iris-autonomyd")] = (
        _autonomyd_launcher().encode("utf-8"),
        "0755",
    )
    files[str(APP_REL / "bin" / "iris-senses")] = (
        _senses_launcher().encode("utf-8"),
        "0755",
    )
    # Systemd user units (installed disabled; Phase 1 enables worker only, Phase 2 enables autonomyd+senses after consent)
    files[str(SYSTEMD_REL / "iris-agent-worker.service")] = (
        _worker_unit().encode("utf-8"),
        "0644",
    )
    files[str(SYSTEMD_REL / "iris-autonomyd.service")] = (
        _autonomyd_unit().encode("utf-8"),
        "0644",
    )
    files[str(SYSTEMD_REL / "iris-senses.service")] = (
        _senses_unit().encode("utf-8"),
        "0644",
    )
    return files


def build(output: Path) -> Path:
    files = _collect_runtime_files()
    manifest = {
        "packet": PACKET,
        "files": [
            {"path": path, "sha256": hashlib.sha256(body).hexdigest(), "mode": mode}
            for path, (body, mode) in sorted(files.items())
        ],
    }
    raw = (json.dumps(manifest, indent=2) + "\n").encode("utf-8")
    stage = output / f"{PACKET}-{hashlib.sha256(raw).hexdigest()[:12]}"
    stage.mkdir(parents=True, exist_ok=False)
    for path, (body, mode) in files.items():
        dest = stage / path
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(body)
        dest.chmod(int(mode, 8))
    (stage / "MANIFEST.json").write_bytes(raw)
    return stage


def main() -> None:
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("output", type=Path)
    args = p.parse_args()
    print(build(args.output))


if __name__ == "__main__":
    main()
