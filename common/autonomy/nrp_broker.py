#!/usr/bin/env python3
"""One local owner for Iris's single-client NRP/1 USB TCP endpoint.

Clients use a mode-0600 Unix socket. ``SUBSCRIBE DURABLE`` receives raw ESP
event lines for the relay to commit in its journal. The
broker connects upstream only while a durable subscriber is present. Ordinary
``SUBSCRIBE`` clients observe the same lines; command clients send NRP/1 frames
and receive their own matching reply. No LAN listener or automatic device
restart is created here.
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
from pathlib import Path
import re
import socket


LOG = logging.getLogger("iris-nrp-broker")
MAX_LINE = 4096
MAX_CLIENTS = 16
FRAME = re.compile(rb"^NRP/1 ([A-Za-z0-9_-]{1,48}) (.{1,4096})$")


class Broker:
    def __init__(self, path: Path, host: str, port: int, *, retry: float = 2.0,
                 command_timeout: float = 20.0):
        self.path, self.host, self.port = path, host, port
        self.retry, self.command_timeout = retry, command_timeout
        self.subscribers: dict[asyncio.StreamWriter, bool] = {}
        self.active_clients: set[asyncio.StreamWriter] = set()
        self.durable_ready = asyncio.Event()
        self.upstream: asyncio.StreamWriter | None = None
        self.command_lock = asyncio.Lock()
        self.pending: tuple[bytes, asyncio.Future[bytes]] | None = None
        self.serial = 0
        self.metrics = {"connects": 0, "disconnects": 0, "events": 0,
                        "dropped": 0, "oversize": 0, "commands": 0,
                        "timeouts": 0}

    @property
    def durable_count(self) -> int:
        return sum(self.subscribers.values())

    def status(self) -> dict:
        return {**self.metrics, "upstream": self.upstream is not None,
                "clients": len(self.active_clients),
                "subscribers": len(self.subscribers), "durable": self.durable_count}

    async def publish(self, line: bytes) -> None:
        failed = []
        # Give the durable relay the first chance to take each event.
        for writer in sorted(tuple(self.subscribers),
                             key=lambda w: not self.subscribers[w]):
            try:
                writer.write(line + b"\n")
                await asyncio.wait_for(writer.drain(), timeout=2)
            except (OSError, ConnectionError, asyncio.TimeoutError):
                failed.append(writer)
        for writer in failed:
            if self.subscribers.get(writer):
                self.metrics["dropped"] += 1
                LOG.error("durable subscriber failed; upstream reset, event may be lost")
                if self.upstream:
                    self.upstream.close()
            self.remove_subscriber(writer)

    def remove_subscriber(self, writer: asyncio.StreamWriter) -> None:
        if writer not in self.subscribers:
            return
        del self.subscribers[writer]
        writer.close()
        if self.durable_count == 0:
            self.durable_ready.clear()
            if self.upstream:
                self.upstream.close()

    async def upstream_loop(self) -> None:
        while True:
            await self.durable_ready.wait()
            try:
                reader, writer = await asyncio.wait_for(
                    asyncio.open_connection(self.host, self.port), timeout=5)
                sock = writer.get_extra_info("socket")
                sock.setsockopt(socket.SOL_SOCKET, socket.SO_KEEPALIVE, 1)
                for option, value in (("TCP_KEEPIDLE", 10), ("TCP_KEEPINTVL", 5),
                                      ("TCP_KEEPCNT", 3)):
                    if hasattr(socket, option):
                        sock.setsockopt(socket.IPPROTO_TCP, getattr(socket, option), value)
                if not self.durable_ready.is_set():
                    writer.close()
                    await writer.wait_closed()
                    continue
                self.upstream = writer
                self.metrics["connects"] += 1
                LOG.info("upstream connected")
                await self.publish(b"BROKER/1 LINK_UP")
                while self.durable_ready.is_set():
                    try:
                        line = await reader.readline()
                    except ValueError as exc:
                        self.metrics["oversize"] += 1
                        raise ValueError("oversize ESP frame") from exc
                    if not line:
                        raise ConnectionError("ESP closed NRP link")
                    if len(line) > MAX_LINE + 1 or not line.endswith(b"\n"):
                        self.metrics["oversize"] += 1
                        raise ValueError("oversize or unterminated ESP frame")
                    line = line.rstrip(b"\r\n")
                    if line.startswith(b"NRP/1 0 EVENT "):
                        self.metrics["events"] += 1
                        await self.publish(line)
                    elif self.pending and line.startswith(b"NRP/1 " + self.pending[0] + b" "):
                        future = self.pending[1]
                        if not future.done():
                            future.set_result(line)
                    else:
                        LOG.warning("unmatched ESP reply or unknown frame")
            except (OSError, ConnectionError, ValueError, asyncio.TimeoutError) as exc:
                LOG.warning("upstream unavailable: %s", exc)
            finally:
                if self.upstream:
                    self.upstream.close()
                    try:
                        await self.upstream.wait_closed()
                    except OSError:
                        pass
                    self.upstream = None
                    self.metrics["disconnects"] += 1
                    await self.publish(b"BROKER/1 LINK_DOWN")
                if self.pending and not self.pending[1].done():
                    self.pending[1].set_exception(ConnectionError("upstream disconnected"))
            await asyncio.sleep(self.retry)

    async def command(self, line: bytes) -> bytes:
        match = FRAME.fullmatch(line)
        if not match or match[1] == b"0" or match[2].startswith(b"EVENT "):
            return b"NRP/1 0 ERR bad_request"
        client_id, body = match.groups()
        if body == b"BROKER_STATUS":
            return b"NRP/1 " + client_id + b" OK " + json.dumps(self.status(),
                          separators=(",", ":")).encode()
        async with self.command_lock:
            if self.upstream is None or self.upstream.is_closing():
                return b"NRP/1 " + client_id + b" ERR broker_offline"
            self.serial += 1
            broker_id = f"b{self.serial}".encode()
            future: asyncio.Future[bytes] = asyncio.get_running_loop().create_future()
            self.pending = (broker_id, future)
            try:
                self.upstream.write(b"NRP/1 " + broker_id + b" " + body + b"\n")
                await asyncio.wait_for(self.upstream.drain(), timeout=2)
                self.metrics["commands"] += 1
                reply = await asyncio.wait_for(future, timeout=self.command_timeout)
                return b"NRP/1 " + client_id + reply[len(b"NRP/1 " + broker_id):]
            except (OSError, ConnectionError, asyncio.TimeoutError):
                self.metrics["timeouts"] += 1
                if self.upstream:
                    self.upstream.close()  # Ambiguous reply: reconnect before next command.
                return b"NRP/1 " + client_id + b" ERR broker_upstream_lost"
            finally:
                self.pending = None

    async def client(self, reader: asyncio.StreamReader,
                     writer: asyncio.StreamWriter) -> None:
        try:
            if len(self.active_clients) >= MAX_CLIENTS:
                writer.write(b"BROKER/1 ERR too_many_clients\n")
                await writer.drain()
                return
            self.active_clients.add(writer)
            first = await asyncio.wait_for(reader.readline(), timeout=10)
            if first in (b"SUBSCRIBE\n", b"SUBSCRIBE DURABLE\n"):
                durable = first == b"SUBSCRIBE DURABLE\n"
                self.subscribers[writer] = durable
                writer.write(b"BROKER/1 READY\n")
                await writer.drain()
                if durable:
                    self.durable_ready.set()
                while await reader.read(1):
                    pass
                return
            line = first
            while line:
                if len(line) > MAX_LINE + 1 or not line.endswith(b"\n"):
                    writer.write(b"NRP/1 0 ERR oversize_or_unterminated\n")
                    await writer.drain()
                    return
                reply = await self.command(line.rstrip(b"\r\n"))
                writer.write(reply + b"\n")
                await writer.drain()
                line = await reader.readline()
        except (OSError, ConnectionError, asyncio.TimeoutError):
            pass
        finally:
            self.active_clients.discard(writer)
            self.remove_subscriber(writer)
            writer.close()
            try:
                await writer.wait_closed()
            except OSError:
                pass

    async def serve(self) -> None:
        self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.path.parent, 0o700)
        if self.path.exists() or self.path.is_symlink():
            if not self.path.is_socket():
                raise RuntimeError(f"refusing non-socket path {self.path}")
            with socket.socket(socket.AF_UNIX) as probe:
                if probe.connect_ex(str(self.path)) == 0:
                    raise RuntimeError(f"broker already running at {self.path}")
            self.path.unlink()
        server = await asyncio.start_unix_server(self.client, path=str(self.path),
                                                  limit=MAX_LINE + 2)
        os.chmod(self.path, 0o600)
        upstream_task = asyncio.create_task(self.upstream_loop())
        try:
            async with server:
                await server.serve_forever()
        finally:
            upstream_task.cancel()
            await asyncio.gather(upstream_task, return_exceptions=True)
            if self.upstream:
                self.upstream.close()
            self.path.unlink(missing_ok=True)


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--socket", type=Path, required=True)
    parser.add_argument("--host", required=True)
    parser.add_argument("--port", type=int, default=4242)
    parser.add_argument("--retry", type=float, default=2.0)
    parser.add_argument("--command-timeout", type=float, default=20.0)
    args = parser.parse_args()
    logging.basicConfig(level=logging.INFO, format="%(asctime)s %(name)s %(levelname)s %(message)s")
    asyncio.run(Broker(args.socket, args.host, args.port, retry=args.retry,
                       command_timeout=args.command_timeout).serve())


if __name__ == "__main__":
    main()
