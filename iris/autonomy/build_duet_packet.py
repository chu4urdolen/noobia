"""Stage Iris's VM preview, watch inspection and restore checks."""
from pathlib import Path

from build_play_packet import TOOLS, main

if __name__ == '__main__':
    main('iris-duet-v1', {
        Path('home/iris/iris-noobia/DUET_PACKET.md'): 'iris/autonomy/DUET_PACKET.md',
        TOOLS/'iris_vm_write.py': 'common/autonomy/tools/iris_vm_write.py',
        TOOLS/'iris_vm_sequence.py': 'common/autonomy/tools/iris_vm_sequence.py',
    })
