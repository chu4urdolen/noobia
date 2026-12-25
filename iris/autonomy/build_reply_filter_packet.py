#!/usr/bin/env python3
"""Stage Iris's reviewed agent reply filter as a single-file install packet."""

import hashlib
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
SOURCE = REPO / 'common/autonomy/agent/agent.py'
STAGING = REPO / 'iris/private/reply-filter-staging'
PACKET = 'iris-reply-filter-v1'
DEST = Path('home/iris/noobia/autonomy/agent/agent.py')


def main(packet=PACKET, staging=STAGING):
    data = SOURCE.read_bytes()
    manifest = {
        'packet': packet,
        'files': [{'path': DEST.as_posix(), 'sha256': hashlib.sha256(data).hexdigest(),
                   'mode': '0644'}],
    }
    raw = (json.dumps(manifest, indent=2) + '\n').encode()
    digest = hashlib.sha256(raw).hexdigest()
    stage = staging / f'{packet}-{digest[:12]}'
    target = stage / DEST
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(data)
    target.chmod(0o644)
    (stage / 'MANIFEST.json').write_bytes(raw)
    print(json.dumps({'stage': str(stage), 'manifest_sha256': digest,
                      'source_sha256': manifest['files'][0]['sha256']}))


if __name__ == '__main__':
    main()
