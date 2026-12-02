#!/usr/bin/env python3
"""Lynx's agent worker: the common worker with her /etc/noobia/noob.json (HARNESS.md H4b).

Installed as /usr/local/bin/lynx-agent-worker (run by /etc/init.d/lynx-agent-worker).
The code is common/autonomy/agent/worker.py (on Lynx: /usr/local/lib/noobia/autonomy/agent/worker.py);
her paths, Aigel reply, and body checks (battery, heat) are in her noob.json agent.worker section.
"""
import os
import runpy
import sys

WORKER = os.environ.get('NOOB_AGENT_WORKER', '/usr/local/lib/noobia/autonomy/agent/worker.py')
sys.argv[0] = WORKER
runpy.run_path(WORKER, run_name='__main__')
