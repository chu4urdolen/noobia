#!/usr/bin/env python3
"""Lynx's agent queue and stop controls: the common noob-agentctl (common/autonomy/agent/ctl.py,
PLACEMENT.md C12) with her paths and OpenRC service. Same commands and output as before, except
that a submitted prompt is now read whole (it was cut at 8001 characters; Principle 11)."""
import os
import sys

for _p in (os.environ.get('NOOB_AGENT_DIR', '/usr/local/lib/noobia/autonomy/agent'),
           os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../../common/autonomy/agent')):
    if os.path.isfile(os.path.join(_p, 'ctl.py')) and _p not in sys.path:
        sys.path.insert(0, _p)
        break

import ctl  # noqa: E402

if __name__ == '__main__':
    raise SystemExit(ctl.main(jobs='/var/lib/lynx-agent/jobs', stop='/var/lib/lynx-agent/stop',
                              service='lynx-agent-worker', init='openrc'))
