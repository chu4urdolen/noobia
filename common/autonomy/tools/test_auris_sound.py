#!/usr/bin/env python3
"""Unit tests for common/autonomy/tools/auris_sound.py (including Iris ESP32 SD_READ fetch)."""
from __future__ import annotations

import base64
from pathlib import Path
import socket
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import auris_sound as tool  # noqa: E402


class AurisSoundTest(unittest.TestCase):
    def test_inline_local_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            wav = Path(tmp) / "clip.wav"
            wav.write_bytes(b"RIFFtestwav")
            req = {"audio_path": str(wav)}
            tool._inline_file(req, "audio_path", "audio_b64", "format")
            self.assertNotIn("audio_path", req)
            self.assertEqual(req["format"], "wav")
            self.assertEqual(base64.b64decode(req["audio_b64"]), b"RIFFtestwav")

    def test_sd_audio_read_over_unix_broker_socket(self):
        payload = b"RIFF" + bytes(range(256)) * 3 + b"END!"
        with tempfile.TemporaryDirectory() as tmp:
            sock_path = str(Path(tmp) / "nrp.sock")
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(sock_path)
            srv.listen(1)

            def serve_one():
                conn, _ = srv.accept()
                with conn, conn.makefile("rb") as rf:
                    while True:
                        line = rf.readline(4096)
                        if not line:
                            break
                        parts = line.decode("utf-8").strip().split()
                        req_id = parts[1]
                        offset = int(parts[4])
                        chunk_sz = int(parts[5])
                        path = parts[6].strip('"')
                        chunk = payload[offset:offset + chunk_sz]
                        eof = 1 if offset + len(chunk) >= len(payload) else 0
                        reply = (
                            f"NRP/1 {req_id} OK value={len(chunk)} "
                            f"detail=path={path} offset={offset} size={len(payload)} data={chunk.hex()} eof={eof}\n"
                        )
                        conn.sendall(reply.encode("utf-8"))
                        if eof:
                            break
                srv.close()

            t = threading.Thread(target=serve_one, daemon=True)
            t.start()
            req = {"audio_path": "/audio/audio_12345.wav"}
            tool._inline_file(req, "audio_path", "audio_b64", "format", broker_socket=sock_path)
            t.join(timeout=3.0)
            self.assertNotIn("audio_path", req)
            self.assertEqual(req["format"], "wav")
            self.assertEqual(base64.b64decode(req["audio_b64"]), payload)

    def test_traversal_or_non_audio_sd_path_is_rejected(self):
        for bad in ("/audio/../secret.wav", "/audio/sub/clip.wav", "/programs/foo.nvm", "/nonexistent/clip.wav"):
            with self.assertRaises(ValueError):
                tool._inline_file({"audio_path": bad}, "audio_path", "audio_b64", "format",
                                  sd_reader=lambda _p: b"should-not-run")


if __name__ == "__main__":
    unittest.main()
