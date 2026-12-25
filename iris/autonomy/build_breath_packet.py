"""Stage Iris's quiet lights and free-time choices."""
from pathlib import Path

from build_play_packet import TOOLS, main

if __name__ == '__main__':
    main('iris-breath-v1', {
        Path('home/iris/iris-noobia/BREATH_PACKET.md'): 'iris/autonomy/BREATH_PACKET.md',
        TOOLS/'iris_vm_write.py': 'common/autonomy/tools/iris_vm_write.py',
        Path('home/iris/noobia/autonomy/agent/agent.py'): 'common/autonomy/agent/agent.py',
    })
