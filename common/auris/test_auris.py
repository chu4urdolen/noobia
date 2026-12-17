"""Tests for Auris core pipeline, failure isolation, CLI, HTTP service, and MCP catalogue."""
from __future__ import annotations

import base64
import json
import math
import os
import struct
import subprocess
import sys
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
from common.auris.mcp_tools import load as load_mcp_tools
from common.auris.orchestrator import (
    analyse_audio,
    compare_sounds,
    compare_voices,
    format_compare_report,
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


def _make_hum_wav(path: Path, base_hz: float = 50.0, dur_s: float = 1.5, sr: int = 16000) -> Path:
    n = int(sr * dur_s)
    samples = [
        int(12000 * math.sin(2.0 * math.pi * base_hz * i / sr)
            + 5000 * math.sin(2.0 * math.pi * (2 * base_hz) * i / sr))
        for i in range(n)
    ]
    with wave.open(str(path), "wb") as wf:
        wf.setnchannels(1)
        wf.setsampwidth(2)
        wf.setframerate(sr)
        wf.writeframes(struct.pack(f"<{n}h", *samples))
    return path


def _make_pulsed_wav(path: Path, dur_s: float = 1.6, sr: int = 16000) -> Path:
    n = int(sr * dur_s)
    samples = [0] * n
    for t0 in (0.2, 0.55, 0.9, 1.25):
        i0 = int(t0 * sr)
        burst = int(0.05 * sr)
        for k in range(burst):
            if i0 + k < n:
                env = math.sin(math.pi * k / burst)
                samples[i0 + k] = int(20000 * env * math.sin(2.0 * math.pi * 1200.0 * k / sr))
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

    def test_sound_analysis_hum_and_onsets(self) -> None:
        hum_wav = _make_hum_wav(Path(self.tmp.name) / "hum50.wav", base_hz=50.0)
        pulse_wav = _make_pulsed_wav(Path(self.tmp.name) / "pulses.wav")

        rep_hum = analyse_audio(hum_wav, profile="sound", adapters=["sox_quality", "sound_analysis"])
        snd_h = rep_hum["sound"]
        self.assertTrue(snd_h["tones_and_hum"]["hum_detected"])
        self.assertEqual(snd_h["tones_and_hum"]["hum_hz"], 50)
        self.assertIn("50hz-hum", snd_h["character"])
        self.assertGreater(snd_h["spectrum"]["bands_pct"]["sub_bass_20_80hz"], 50.0)
        self.assertIn("AURIS / Sound report", format_text_report(rep_hum))

        rep_p = analyse_audio(pulse_wav, profile="sound", adapters=["sox_quality", "sound_analysis"])
        snd_p = rep_p["sound"]
        self.assertGreaterEqual(snd_p["onsets"]["count"], 3)
        self.assertGreater(snd_p["loudness_envelope"]["dynamic_range_db"], 10.0)
        self.assertTrue(snd_p["loudness_envelope"]["points"])

    def test_compare_sounds_and_mcp_and_dropin(self) -> None:
        hum_wav = _make_hum_wav(Path(self.tmp.name) / "hum50.wav", base_hz=50.0)
        pulse_wav = _make_pulsed_wav(Path(self.tmp.name) / "pulses.wav")

        comp = compare_sounds(hum_wav, pulse_wav)
        self.assertEqual(comp["profile"], "sound")
        self.assertIsNotNone(comp["mfcc_cosine_similarity"])
        self.assertTrue(comp["hum_comparison"]["a"]["detected"])
        self.assertFalse(comp["hum_comparison"]["b"]["detected"])
        self.assertIn("AURIS / Sound comparison", format_compare_report(comp))

        mcp_names = {schema["name"] for schema, _ in load_mcp_tools()}
        self.assertIn("auris_sound_analyse", mcp_names)
        self.assertIn("auris_sound_compare", mcp_names)

        # Test HTTP /sound/analyse and /sound/compare via the drop-in auris_sound.py tool
        server = ThreadingHTTPServer(("127.0.0.1", 0), AurisHandler)
        port = server.server_address[1]
        t = threading.Thread(target=server.serve_forever, daemon=True)
        t.start()
        try:
            env = dict(os.environ, AURIS_SERVICE_URL=f"http://127.0.0.1:{port}")
            tool = Path(__file__).resolve().parents[1] / "autonomy" / "tools" / "auris_sound.py"
            p1 = subprocess.run(
                [sys.executable, str(tool)],
                input=json.dumps({"action": "analyse", "audio_path": str(hum_wav)}),
                capture_output=True, text=True, env=env, timeout=30,
            )
            self.assertEqual(p1.returncode, 0, p1.stdout + p1.stderr)
            out1 = json.loads(p1.stdout)
            self.assertTrue(out1["ok"])
            self.assertTrue(out1["result"]["tones_and_hum"]["hum_detected"])

            p2 = subprocess.run(
                [sys.executable, str(tool)],
                input=json.dumps({"action": "compare", "audio_a_path": str(hum_wav), "audio_b_path": str(pulse_wav)}),
                capture_output=True, text=True, env=env, timeout=45,
            )
            self.assertEqual(p2.returncode, 0, p2.stdout + p2.stderr)
            out2 = json.loads(p2.stdout)
            self.assertTrue(out2["ok"])
            self.assertIsNotNone(out2["result"]["mfcc_cosine_similarity"])
        finally:
            server.shutdown()
            server.server_close()


if __name__ == "__main__":
    unittest.main()
