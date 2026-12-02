#!/usr/bin/env python3
"""Lynx's agent: the common Noob agent with her /etc/noobia/noob.json (HARNESS.md H4).

Installed as /usr/local/bin/lynx-agent; her worker runs it as
``python3 /usr/local/bin/lynx-agent --stdin``. All of the agent's code is in
common/autonomy/agent/agent.py (on Lynx: /usr/local/lib/noobia/autonomy/agent/agent.py);
her words and her body's vocabulary are in her noob.json (lynx/autonomy/noob-agent.json).
"""
import os
import runpy
import sys

AGENT = os.environ.get('NOOB_AGENT', '/usr/local/lib/noobia/autonomy/agent/agent.py')
sys.argv[0] = AGENT
runpy.run_path(AGENT, run_name='__main__')
