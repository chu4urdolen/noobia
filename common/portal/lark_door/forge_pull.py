"""Move Lynx's own Forge messages between local queues and the sealed lane."""

import argparse
import json
import os
from pathlib import Path
import re
import sys
import tempfile
from urllib.error import HTTPError, URLError
from urllib.request import HTTPRedirectHandler, ProxyHandler, Request, build_opener

ADDRESS = "http://10.77.241.3:5088"
OUTBOX_ID = re.compile(r"[0-9T]+-[0-9a-f]{8}")


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


def atomic_json(path, data):
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    with tempfile.NamedTemporaryFile(mode="w", dir=path.parent, delete=False) as fp:
        temporary = Path(fp.name)
        try:
            json.dump(data, fp, ensure_ascii=False)
            fp.flush()
            os.fsync(fp.fileno())
            temporary.replace(path)
        finally:
            temporary.unlink(missing_ok=True)


def pull(base, key, queue):
    # A configured HTTP proxy must never see this credential or message body.
    client = build_opener(ProxyHandler({}), NoRedirect())

    def call(path, data=None):
        headers = {"Authorization": f"Bearer {key}", "Content-Type": "application/json"}
        request = Request(ADDRESS + path, headers=headers,
                          data=None if data is None else json.dumps(data).encode())
        with client.open(request, timeout=30) as reply:
            return json.load(reply)

    inbox = call("/v1/inbox")
    acknowledged = []
    for item in inbox["inbox"]:
        queue.create_job(f"CHAT: {item['sender']}: {item['message']}", job_id=item["job"])
        acknowledged.append(item["id"])
    if acknowledged:
        call("/v1/ack", acknowledged)
    atomic_json(base / "presence.json", inbox["presence"])
    for path in sorted((base / "outbox").glob("*.json")):
        if not OUTBOX_ID.fullmatch(path.stem):
            continue
        try:
            message = json.loads(path.read_text())
        except (FileNotFoundError, ValueError):
            continue
        if message.get("mode") != "say" or message.get("id") != path.stem:
            continue
        try:
            result = call("/v1/outbox", message)
        except HTTPError as exc:
            if exc.code == 400:
                continue  # Outside this lane's scope. Leave for the ordinary Forge collector.
            raise
        atomic_json(base / "results" / path.name, result)
        path.unlink(missing_ok=True)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--key-file", type=Path, required=True)
    parser.add_argument("--outbox", type=Path, default=Path("/var/lib/noobia/forge-talk"))
    parser.add_argument("--jobs", type=Path, default=Path("/var/lib/lynx-agent/jobs"))
    args = parser.parse_args()
    sys.path[:0] = ["/usr/local/share/lynx/agent", "/usr/local/lib/noobia/autonomy"]
    from lynx_agent_queue import JobQueue

    try:
        pull(args.outbox, args.key_file.read_text(encoding="ascii").strip(), JobQueue(args.jobs))
    except (OSError, URLError) as exc:
        print(f"Lark Door Forge unavailable ({type(exc).__name__})", file=sys.stderr)
        sys.exit(1)
