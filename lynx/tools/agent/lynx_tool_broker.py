#!/usr/bin/env python3
"""Lynx's tool broker (LNX-73): the common broker with her /etc/noobia/noob.json (HARNESS.md H4b).

Installed as /usr/local/libexec/lynx/lynx-tool-broker (run by /etc/init.d/lynx-tool-broker as
``lynx-tool-broker serve --group lynx-agent``). The code is common/autonomy/agent/broker.py
(on Lynx: /usr/local/lib/noobia/autonomy/agent/broker.py); her catalogue, socket and log
paths come from her noob.json.
"""
import os
import runpy
import sys

BROKER = os.environ.get('NOOB_TOOL_BROKER', '/usr/local/lib/noobia/autonomy/agent/broker.py')
sys.argv[0] = BROKER
runpy.run_path(BROKER, run_name='__main__')
