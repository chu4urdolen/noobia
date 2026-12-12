"""Offline single-client transport checks for Iris's NRP broker."""

import asyncio
import os
from pathlib import Path
import subprocess
import tempfile
import unittest

from nrp_broker import Broker, MAX_CLIENTS


class BrokerTest(unittest.IsolatedAsyncioTestCase):
    async def asyncSetUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.path = Path(self.tmp.name) / "nrp.sock"
        self.connections = 0
        self.requests = []

        async def esp(reader, writer):
            self.connections += 1
            try:
                while line := await reader.readline():
                    self.requests.append(line)
                    rid = line.split(b" ", 2)[1]
                    writer.write(b"NRP/1 0 EVENT TEST src=esp\n")
                    result = (b"OK size=3 data=616263 eof=1" if b"SD_READ" in line else
                              b"OK pong")
                    writer.write(b"NRP/1 " + rid + b" " + result + b"\n")
                    await writer.drain()
            finally:
                writer.close()
                await writer.wait_closed()

        self.esp = await asyncio.start_server(esp, "127.0.0.1", 0)
        port = self.esp.sockets[0].getsockname()[1]
        self.broker = Broker(self.path, "127.0.0.1", port, retry=.01,
                             command_timeout=.3)
        self.server = await asyncio.start_unix_server(self.broker.client,
                                                       path=str(self.path))
        self.upstream = asyncio.create_task(self.broker.upstream_loop())

    async def asyncTearDown(self):
        self.upstream.cancel()
        await asyncio.gather(self.upstream, return_exceptions=True)
        self.server.close()
        self.esp.close()
        await self.server.wait_closed()
        await self.esp.wait_closed()
        self.tmp.cleanup()

    async def connect(self):
        return await asyncio.open_unix_connection(str(self.path))

    async def test_no_upstream_without_durable_subscriber(self):
        reader, writer = await self.connect()
        writer.write(b"NRP/1 myid PING\n")
        await writer.drain()
        self.assertEqual(await reader.readline(), b"NRP/1 myid ERR broker_offline\n")
        self.assertEqual(self.connections, 0)
        writer.close()
        await writer.wait_closed()

    async def test_command_clients_count_toward_connection_limit(self):
        clients = [await self.connect() for _ in range(MAX_CLIENTS)]
        extra, extra_writer = await self.connect()
        self.assertEqual(await asyncio.wait_for(extra.readline(), 1),
                         b"BROKER/1 ERR too_many_clients\n")
        self.assertEqual(self.broker.status()["clients"], MAX_CLIENTS)
        for _, writer in clients:
            writer.close()
            await writer.wait_closed()
        extra_writer.close()
        await extra_writer.wait_closed()

    async def test_one_upstream_for_events_and_distinct_command_ids(self):
        events, durable = await self.connect()
        durable.write(b"SUBSCRIBE DURABLE\n")
        await durable.drain()
        self.assertEqual(await events.readline(), b"BROKER/1 READY\n")
        self.assertEqual(await asyncio.wait_for(events.readline(), 1),
                         b"BROKER/1 LINK_UP\n")
        first, one = await self.connect()
        second, two = await self.connect()
        one.write(b"NRP/1 same PING\n")
        two.write(b"NRP/1 same INFO\n")
        await one.drain()
        await two.drain()
        self.assertEqual(await first.readline(), b"NRP/1 same OK pong\n")
        self.assertEqual(await second.readline(), b"NRP/1 same OK pong\n")
        self.assertEqual(await events.readline(), b"NRP/1 0 EVENT TEST src=esp\n")
        self.assertEqual(await events.readline(), b"NRP/1 0 EVENT TEST src=esp\n")
        self.assertEqual(self.connections, 1)
        self.assertEqual(len(self.requests), 2)
        self.assertNotEqual(self.requests[0].split(b" ")[1],
                            self.requests[1].split(b" ")[1])
        for writer in (one, two, durable):
            writer.close()
            await writer.wait_closed()

    async def test_durable_disconnect_closes_upstream(self):
        events, durable = await self.connect()
        durable.write(b"SUBSCRIBE DURABLE\n")
        await durable.drain()
        await events.readline()
        await asyncio.wait_for(events.readline(), 1)
        durable.close()
        await durable.wait_closed()
        await asyncio.sleep(.05)
        self.assertIsNone(self.broker.upstream)
        self.assertEqual(self.broker.durable_count, 0)

    async def test_noob_files_uses_broker_for_chunked_fetch(self):
        events, durable = await self.connect()
        durable.write(b"SUBSCRIBE DURABLE\n")
        await durable.drain()
        await events.readline()
        await asyncio.wait_for(events.readline(), 1)
        root = Path(__file__).resolve().parents[2]
        target = Path(self.tmp.name) / "out"
        target.mkdir()
        env = os.environ.copy()
        env.update(NOOB_FILES_CONFIG="/dev/null", NOOB_IMG_DIR=str(target),
                   IRIS_NRP_SOCKET=str(self.path),
                   IRIS_NRP_CLIENT=str(root / "common/autonomy/nrp_client.py"))
        result = await asyncio.to_thread(subprocess.run,
            ["bash", str(root / "common/neo/tools/noob-files"), "fetch", "/test/a.jpg"],
            env=env, text=True, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertEqual((target / "a.jpg").read_bytes(), b"abc")
        durable.close()
        await durable.wait_closed()

    async def test_irisctl_uses_broker_without_preempting_collector(self):
        events, durable = await self.connect()
        durable.write(b"SUBSCRIBE DURABLE\n")
        await durable.drain()
        await events.readline()
        await asyncio.wait_for(events.readline(), 1)
        root = Path(__file__).resolve().parents[2]
        env = os.environ.copy()
        env.update(IRIS_NRP_SOCKET=str(self.path),
                   IRIS_NRP_CLIENT=str(root / "common/autonomy/nrp_client.py"))
        result = await asyncio.to_thread(subprocess.run,
            ["bash", str(root / "common/neo/irisctl-usb"), "ping"],
            env=env, text=True, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 0, result.stderr)
        self.assertIn("OK pong", result.stdout)
        self.assertEqual(await events.readline(), b"NRP/1 0 EVENT TEST src=esp\n")
        self.assertEqual(self.connections, 1)
        durable.close()
        await durable.wait_closed()


if __name__ == "__main__":
    unittest.main()
