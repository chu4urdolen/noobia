"""Lynx's agent job queue is the common one (HARNESS.md H4b): common/autonomy/agent/jobqueue.py.

On Lynx this file is /usr/local/share/lynx/agent/lynx_agent_queue.py and the
common module is /usr/local/lib/noobia/autonomy/agent/jobqueue.py. Kept so
lynx-agent-queue, lynx-agentctl, lynx-noobd and lynx-chat-send keep importing
``lynx_agent_queue`` unchanged. Same files on disk, same API (plus retry and
recover_running)."""
import os
import sys

for _p in (os.environ.get('NOOB_AGENT_DIR', '/usr/local/lib/noobia/autonomy/agent'),
           os.path.join(os.path.dirname(os.path.abspath(__file__)), '../../../common/autonomy/agent')):
    if os.path.isfile(os.path.join(_p, 'jobqueue.py')) and _p not in sys.path:
        sys.path.insert(0, _p)
        break

from jobqueue import ID, JobQueue, QueueError  # noqa: E402,F401
