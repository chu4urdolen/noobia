"""Stage the reviewed Iris play overlay and her conditions together."""
import hashlib
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
PACKET = 'iris-play-v1'
TOOLS = Path('var/lib/noobia/tools')
SOURCES = {
    Path('home/iris/iris-noobia/PLAY_PACKET.md'): 'iris/autonomy/PLAY_PACKET.md',
    TOOLS/'iris_sound.py': 'common/autonomy/tools/iris_sound.py',
    TOOLS/'iris_vm_sequence.py': 'common/autonomy/tools/iris_vm_sequence.py',
    TOOLS/'iris_vm_write.py': 'common/autonomy/tools/iris_vm_write.py',
    Path('home/iris/noobia/autonomy/agent/agent.py'): 'common/autonomy/agent/agent.py',
}


def main(packet=PACKET, sources=SOURCES):
    files = []
    for path, source in sources.items():
        data = (REPO / source).read_bytes()
        files.append({'path': str(path), 'sha256': hashlib.sha256(data).hexdigest(),
                      'mode': '0755' if path.parent == TOOLS else '0644'})
    raw = (json.dumps({'packet': packet, 'files': files}, indent=2) + '\n').encode()
    digest = hashlib.sha256(raw).hexdigest()
    stage = REPO / 'iris/private/play-staging' / f'{packet}-{digest[:12]}'
    for entry in files:
        dest = stage / entry['path']
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes((REPO / sources[Path(entry['path'])]).read_bytes())
        dest.chmod(int(entry['mode'], 8))
        if hashlib.sha256(dest.read_bytes()).hexdigest() != entry['sha256']:
            raise RuntimeError(f'Source changed: {dest}')
    (stage/'MANIFEST.json').write_bytes(raw)
    print(stage, digest)


if __name__ == '__main__':
    main()
