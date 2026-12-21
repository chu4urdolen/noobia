"""Lynx's Forge mailbox over the inner WireGuard interface."""

import argparse
import os
from datetime import datetime
import hmac
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import re
import sys
import time

sys.path.insert(0, str(Path(os.environ.get("NOOBIA", "/noobia")) / "common" / "forge_talk"))
import forge_talk as forge

ADDRESS = "10.77.241.3"
LYNX_ADDRESS = "10.77.241.2"
PORT = 5088
KEY_PATTERN = re.compile(r"[0-9a-f]{64}")
MESSAGE_ID = re.compile(r"[0-9T]+-[0-9a-f]{8}")


def snapshot():
    view = forge.read_presence(max_age=90) or {}
    result = forge.presence_snapshot(forge.find("Lynx"), view.get("noobs") or {})
    return {"heartbeat": result["heartbeat"], "me": "Lynx", "noobs": result["noobs"]}


def inbound():
    cutoff = time.time() - forge.HELD_EXPIRE_S
    with forge.db() as conn:
        rows = conn.execute(
            "SELECT id, at, sender, text FROM messages "
            "WHERE target = 'Lynx' AND status = 'held' ORDER BY id"
        ).fetchall()
    return [
        {"id": msg_id, "sender": sender, "message": forge.held_body(at, sender, text)[0],
         "job": forge.held_job_id(msg_id)}
        for msg_id, at, sender, text in rows
        if datetime.fromisoformat(at).timestamp() >= cutoff
    ]


def ack(ids):
    with forge.db() as conn:
        for msg_id in ids:
            conn.execute(
                "UPDATE messages SET status = 'delivered-later', detail = ? "
                "WHERE target = 'Lynx' AND status = 'held' AND id = ?",
                ("queued durably by Lynx over Lark Door", msg_id),
            )


def send(sender, target, message):
    return forge.say(sender, target, message, relayed=True, aloud=False)


def submit(item):
    if not isinstance(item, dict):
        raise ValueError("expected an outbox message")
    msg_id = item.get("id")
    target = item.get("to")
    body = item.get("message")
    created = item.get("created")
    if not isinstance(msg_id, str) or not MESSAGE_ID.fullmatch(msg_id):
        raise ValueError("invalid outbox ID")
    if item.get("mode") != "say" or target not in (
        "Aria", "Banshee", "Gwyn", "Dushich", "Argus", "Iris"
    ) or not isinstance(body, str) or not body.strip() or re.match(r"\s*\[(?:to rose|my letters)\]", body, re.I):
        raise ValueError("only direct Forge messages to other residents use this lane")
    if type(created) not in (int, float) or not 0 < created <= time.time() + 60:
        raise ValueError("invalid creation time")
    return forge.dispatch_outbox(forge.find("Lynx"), [item], send)[msg_id]


class Listener(HTTPServer):
    def get_request(self):
        conn, peer = super().get_request()
        conn.settimeout(10)
        return conn, peer


class Handler(BaseHTTPRequestHandler):
    def log_message(self, *_):
        # The Forge ledger carries delivery state. No HTTP request logs.
        pass

    def _reply(self, status, data):
        body = json.dumps(data, ensure_ascii=False).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def _authorized(self):
        try:
            key = self.server.key_file.read_text(encoding="ascii").strip()
        except (OSError, UnicodeError):
            return False
        header = self.headers.get("Authorization", "").encode("latin-1")
        return (self.client_address[0] == LYNX_ADDRESS and KEY_PATTERN.fullmatch(key)
                and hmac.compare_digest(header, f"Bearer {key}".encode("ascii")))

    def do_GET(self):
        if not self._authorized():
            self._reply(403, {"error": "credential required"})
        elif self.path == "/v1/inbox":
            self._reply(200, {"inbox": inbound(), "presence": snapshot()})
        else:
            self._reply(404, {"error": "unknown path"})

    def do_POST(self):
        if not self._authorized():
            self._reply(403, {"error": "credential required"})
            return
        if self.path not in ("/v1/outbox", "/v1/ack"):
            self._reply(404, {"error": "unknown path"})
            return
        try:
            size = int(self.headers["Content-Length"])
            if size < 1:
                raise ValueError("invalid body length")
            data = json.loads(self.rfile.read(size))
            if self.path == "/v1/outbox":
                result = submit(data)
            else:
                if type(data) is not list or any(type(i) is not int or not 0 < i < 2**63 for i in data):
                    raise ValueError("expected numeric inbox IDs")
                ack(data)
                result = {"ok": True}
        except (ValueError, TypeError, RecursionError):
            self._reply(400, {"error": "invalid or out-of-scope Forge request"})
            return
        self._reply(200, result)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--key-file", type=Path, required=True)
    args = parser.parse_args()
    with Listener((ADDRESS, PORT), Handler) as server:
        server.key_file = args.key_file
        server.serve_forever()
