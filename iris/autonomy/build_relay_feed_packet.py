#!/usr/bin/env python3
"""Stage Iris's relay->autonomy feed as a hash-pinned install packet for Neo (iris user).

The packet carries the relay feed, corrected Sensekit readers, speech timestamp,
and the two user units that drive the Neo feed. It does NOT run systemctl; the enable steps
live in RELAY_FEED_PACKET.md and are executed under Iris consent by Aria.
"""

import hashlib
import json
from pathlib import Path

REPO = Path(__file__).resolve().parents[2]
STAGING = REPO / 'iris/private/relay-feed-staging'
PACKET = 'iris-relay-feed-v1'
FILES = [
    # relpath in stage -> source file -> mode
    ('home/iris/iris-senses-relay.py', REPO / 'iris/senses/relay.py', '0644'),
    ('home/iris/noobia/iris_readers.py', REPO / 'iris/senses/readers.py', '0644'),
    ('var/lib/noobia/iris/tool-runtime/iris_tools.py', REPO / 'iris/mcp/iris_tools.py', '0644'),
    ('home/iris/iris-noobia/autonomy/patterns.json', REPO / 'iris/autonomy/patterns.json', '0644'),
    ('home/iris/.config/systemd/user/iris-relay-feed.service',
     REPO / 'iris/senses/iris-relay-feed.service', '0644'),
    ('home/iris/.config/systemd/user/iris-relay-feed.timer',
     REPO / 'iris/senses/iris-relay-feed.timer', '0644'),
]


def build(out: Path | None = None) -> Path:
    manifest = {'packet': PACKET, 'files': []}
    for dest, source, mode in FILES:
        data = Path(source).read_bytes()
        manifest['files'].append({
            'path': dest,
            'sha256': hashlib.sha256(data).hexdigest(),
            'mode': mode,
        })
    raw = (json.dumps(manifest, indent=2) + '\n').encode()
    digest = hashlib.sha256(raw).hexdigest()
    stage = (out or STAGING) / f'{PACKET}-{digest[:12]}'
    for dest, source, mode in FILES:
        target = stage / dest
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(Path(source).read_bytes())
        target.chmod(int(mode, 8))
    (stage / 'MANIFEST.json').write_bytes(raw)
    return stage


def main() -> int:
    stage = build()
    manifest = json.loads((stage / 'MANIFEST.json').read_text(encoding='utf-8'))
    print(json.dumps({
        'stage': str(stage),
        'manifest_sha256': hashlib.sha256((stage / 'MANIFEST.json').read_bytes()).hexdigest(),
        'files': {f['path']: f['sha256'] for f in manifest['files']},
    }))
    return 0


if __name__ == '__main__':
    raise SystemExit(main())
