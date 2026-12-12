#!/usr/bin/env python3
"""Local Unix-socket client for an NRP/1 broker.

``request FRAME`` sends one complete NRP/1 line. ``pipe`` keeps a connection
open and forwards framed stdin/stdout for tools that issue many requests.
"""

import argparse
import os
import selectors
import socket
import sys


def connect(path: str, timeout: float) -> socket.socket:
    sock = socket.socket(socket.AF_UNIX)
    sock.settimeout(timeout)
    sock.connect(path)
    return sock


def request(path: str, frame: str, timeout: float) -> int:
    if not frame.startswith("NRP/1 ") or "\n" in frame or len(frame) > 4096:
        raise ValueError("expected one NRP/1 frame")
    request_id = frame.split(" ", 2)[1]
    with connect(path, timeout) as sock:
        sock.sendall((frame + "\n").encode())
        with sock.makefile("rb") as stream:
            line = stream.readline(4098)
    if not line or len(line) > 4097:
        raise ConnectionError("broker returned no bounded reply")
    reply = line.decode("utf-8", "replace").rstrip("\r\n")
    if not reply.startswith(f"NRP/1 {request_id} "):
        raise ValueError("broker reply ID mismatch")
    print(reply)
    return 1 if reply.startswith(f"NRP/1 {request_id} ERR ") else 0


def pipe(path: str, timeout: float) -> int:
    with connect(path, timeout) as sock:
        selector = selectors.DefaultSelector()
        selector.register(sys.stdin.buffer, selectors.EVENT_READ)
        selector.register(sock, selectors.EVENT_READ)
        while True:
            for key, _ in selector.select():
                if key.fileobj is sys.stdin.buffer:
                    data = os.read(sys.stdin.fileno(), 4096)
                    if not data:
                        return 0
                    sock.sendall(data)
                else:
                    data = sock.recv(4096)
                    if not data:
                        return 1
                    sys.stdout.buffer.write(data)
                    sys.stdout.buffer.flush()


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", default=os.environ.get("IRIS_NRP_SOCKET"),
                        required="IRIS_NRP_SOCKET" not in os.environ)
    parser.add_argument("--timeout", type=float, default=20)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("pipe")
    one = sub.add_parser("request")
    one.add_argument("frame")
    args = parser.parse_args()
    try:
        return (pipe(args.socket, args.timeout) if args.action == "pipe" else
                request(args.socket, args.frame, args.timeout))
    except (OSError, ValueError, ConnectionError) as exc:
        print(f"NRP broker client: {exc}", file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
