#!/usr/bin/env python3
"""Unit tests for Lynx's Spectrum Heartbeat RF sonification tool."""

from __future__ import annotations

import json
from pathlib import Path
import socket
import sys
import tempfile
import threading
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import spectrum_heartbeat as sh  # noqa: E402


class SpectrumHeartbeatTest(unittest.TestCase):
    def _sample_snap(self, *, ap_count=12, fiveg=3, util24=4.0, util5=1.5, crowded=False, dom="2.4GHz:ch6"):
        return {
            "updated_at": 1797029000.0,
            "wifi": {
                "ap_count": ap_count,
                "bands": {"2.4GHz": ap_count - fiveg, "5GHz": fiveg},
                "dominant_channel": dom,
                "max_24g_util_pct": util24,
                "max_5g_util_pct": util5,
                "fiveg_crowded": crowded,
            },
            "cellular_5g": {"operstate": "up", "md_state": "ready"},
        }

    def test_quiet_vs_busy_spectrum_scales_bpm_and_mood(self):
        quiet = sh.spectrum_to_rhythm(self._sample_snap(ap_count=4, fiveg=1, util24=1.0, util5=0.5))
        busy = sh.spectrum_to_rhythm(self._sample_snap(ap_count=28, fiveg=8, util24=45.0, util5=30.0, crowded=True))
        self.assertLess(quiet["bpm"], busy["bpm"])
        self.assertEqual(quiet["mood"], "calm and hushed")
        self.assertEqual(busy["mood"], "lively and bustling")
        self.assertGreater(busy["shimmer"], quiet["shimmer"])

    def test_render_beat_pcm_is_valid_stereo_48k_s16le(self):
        rhythm = sh.spectrum_to_rhythm(self._sample_snap(), mode="shimmer")
        pcm = sh.render_beat_pcm(rhythm, beat_index=0, total_beats=4)
        expected_frames = int(round(rhythm["beat_period_s"] * sh.SAMPLE_RATE))
        self.assertEqual(len(pcm), expected_frames * 4)
        self.assertNotEqual(pcm, b"\x00" * len(pcm))

    def test_describe_and_stream_over_unix_socket(self):
        with tempfile.TemporaryDirectory() as tmp:
            snap_path = Path(tmp) / "spectrum.json"
            snap_path.write_text(json.dumps(self._sample_snap()), encoding="utf-8")

            desc = sh.handle_request({"action": "describe"}, snap_path=snap_path)
            self.assertTrue(desc["ok"])
            self.assertFalse(desc["played"])
            self.assertIn("bpm", desc)

            sock_path = Path(tmp) / "mixer.sock"
            received = []
            srv = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
            srv.bind(str(sock_path))
            srv.listen(1)

            def _serve():
                conn, _ = srv.accept()
                while chunk := conn.recv(65536):
                    received.append(chunk)
                conn.close()
                srv.close()

            t = threading.Thread(target=_serve, daemon=True)
            t.start()

            res = sh.handle_request(
                {"action": "pulse", "beats": 2, "mode": "quiet"},
                snap_path=snap_path,
                sock_path=sock_path,
                background=False,
            )
            t.join(timeout=5.0)
            self.assertTrue(res["ok"])
            self.assertTrue(res["played"])
            self.assertEqual(res["beats"], 2)
            self.assertGreater(sum(len(c) for c in received), 100000)


if __name__ == "__main__":
    unittest.main()
