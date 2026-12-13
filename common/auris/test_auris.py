"""Tests for Auris core pipeline, failure isolation, CLI, HTTP service, and MCP catalogue."""
from __future__ import annotations

import base64
import json
import math
import struct
import tempfile
import threading
import unittest
import urllib.request
import wave
from http.server import ThreadingHTTPServer
from pathlib import Path

from common.auris import SCHEMA_VERSION
from common.auris.adapters import list_adapters, run_adapter
from common.auris.audio_io import AudioInputError, prepare_audio
from common.auris.orchestrator import (
    analyse_audio,
    compare_voices,
    format_text_report,
    select_adapters,
)
from common.auris.service import AurisHandler


def _make_sine_wav(path: Path, freq_hz: float = 200.0, dur_s: float = 1.2, sr: int = 16000) -> Path:
    n = int(sr * dur_s)
    samples = [int(14000 * math.sin(2.0 * math.pi * freq_hz * i / sr)) for i in range(n)]
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack(f"<{n}h", *samples))
    return path


class TestAurisCore(unittest.TestCase):
    def setUp(self) -> None:
        self.tmp = tempfile.TemporaryDirectory(prefix="auris-test-")
        self.wav_a = _make_sine_wav(Path(self.tmp.name) / "tone_a.wav", freq_hz=180.0, dur_s=1.2)
        self.wav_b = _make_sine_wav(Path(self.tmp.name) / "tone_b.wav", freq_hz=240.0, dur_s=1.2)

    def tearDown(self) -> None:
        self.tmp.cleanup()

    def test_adapter_registry_and_profiles(self) -> None:
        items = list_adapters()
        names = {a["name"] for a in items}
        self.assertIn("parselmouth_acoustics", names)
        self.assertIn("accent_ylacombe", names)
        quick = select_adapters("quick")
        full = select_adapters("full")
        self.assertLess(len(quick), len(full))
        self.assertIn("parselmouth_acoustics", quick)
        self.assertNotIn("accent_ylacombe", quick)
        self.assertIn("accent_ylacombe", full)

    def test_invalid_audio_raises(self) -> None:
        missing = Path(self.tmp.name) / "does_not_exist.wav"
        with self.assertRaises(AudioInputError):
            prepare_audio(missing)

    def test_quick_analysis_output_contract_and_pitch(self) -> None:
        rep = analyse_audio(
            self.wav_a,
            adapters=["ffmpeg_loudness", "sox_quality", "parselmouth_acoustics", "opensmile_egemaps", "librosa_spectral"],
        )
        required_keys = {
            "schema_version", "input_id", "captured_at", "analysed_at",
            "audio_metadata", "quality", "speech_segments", "speakers",
            "transcript", "acoustics", "accents", "languages", "phonetics",
            "expression", "events", "description", "adapter_results", "warnings",
        }
        self.assertEqual(rep["schema_version"], SCHEMA_VERSION)
        self.assertTrue(required_keys.issubset(rep.keys()))

        # Pitch measurement should closely match our 180 Hz sine wave
        med_f0 = rep["acoustics"]["f0"]["median_hz"]
        self.assertIsNotNone(med_f0)
        self.assertAlmostEqual(med_f0, 180.0, delta=3.0)

        # No clipping on amplitude 14000/32767
        self.assertFalse(rep["quality"]["clipping_detected"])

        # Text report renders cleanly
        txt = format_text_report(rep)
        self.assertIn("AURIS / Voice report", txt)
        self.assertIn("180.", txt)

    def test_unknown_adapter_isolated(self) -> None:
        rep = analyse_audio(self.wav_a, adapters=["sox_quality", "nonexistent_adapter"])
        statuses = {a["adapter"]: a["status"] for a in rep["adapter_results"]}
        self.assertEqual(statuses["sox_quality"], "ok")
        self.assertEqual(statuses["nonexistent_adapter"], "error")

    def test_compare_voices_deltas(self) -> None:
        comp = compare_voices(self.wav_a, self.wav_b, profile="quick")
        delta_f0 = comp["acoustic_deltas_b_minus_a"]["median_f0_hz_delta"]
        self.assertIsNotNone(delta_f0)
        self.assertAlmostEqual(delta_f0, 60.0, delta=5.0)

    def test_http_service_health_and_analyse_b64(self) -> None:
        server = ThreadingHTTPServer(("127.0.0.1", 0), AurisHandler)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            with urllib.request.urlopen(f"http://127.0.0.1:{port}/health", timeout=5) as r:
                health = json.loads(r.read().decode())
            self.assertEqual(health["status"], "ok")

            payload = json.dumps({
                "audio_b64": base64.b64encode(self.wav_a.read_bytes()).decode("ascii"),
                "format": "wav",
                "adapters": ["sox_quality", "parselmouth_acoustics"],
            }).encode("utf-8")
            req = urllib.request.Request(
                f"http://127.0.0.1:{port}/analyse",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=30) as r:
                body = json.loads(r.read().decode())
            self.assertAlmostEqual(body["acoustics"]["f0"]["median_hz"], 180.0, delta=3.0)
            self.assertIn("AURIS / Voice report", body["text_report"])
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
