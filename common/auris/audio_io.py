"""Audio validation, metadata inspection, and per-model audio preparation."""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict, Optional

FFMPEG = shutil.which("ffmpeg") or "/usr/bin/ffmpeg"
FFPROBE = shutil.which("ffprobe") or "/usr/bin/ffprobe"
SOX = shutil.which("sox") or "/usr/bin/sox"

MAX_DURATION_S = 600.0  # 10 minutes safety cap
MIN_DURATION_S = 0.05


class AudioInputError(ValueError):
    """Raised when an input audio file is missing, unreadable, or unsupported."""


@dataclass
class PreparedAudio:
    """Working audio copies for a single analysis session."""

    input_path: Path
    input_id: str
    workdir: Path
    native_wav: Path
    mono16k_wav: Path
    metadata: Dict[str, Any]
    keep_temp: bool = False

    def cleanup(self) -> None:
        if not self.keep_temp and self.workdir.exists():
            shutil.rmtree(self.workdir, ignore_errors=True)


def _sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with path.open("rb") as f:
        for chunk in iter(lambda: f.read(65536), b""):
            h.update(chunk)
    return h.hexdigest()


def probe_audio(path: Path) -> Dict[str, Any]:
    """Inspect container/stream metadata via ffprobe."""
    if not path.is_file():
        raise AudioInputError(f"Audio file not found: {path}")
    size_bytes = path.stat().st_size
    if size_bytes == 0:
        raise AudioInputError(f"Audio file is empty: {path}")

    cmd = [
        FFPROBE,
        "-v", "error",
        "-print_format", "json",
        "-show_format",
        "-show_streams",
        str(path),
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=20, check=False)
    if proc.returncode != 0:
        err = (proc.stderr or "").strip() or f"ffprobe exit {proc.returncode}"
        raise AudioInputError(f"Unsupported or corrupt audio file: {err}")

    try:
        info = json.loads(proc.stdout)
    except json.JSONDecodeError as exc:
        raise AudioInputError(f"ffprobe returned invalid JSON: {exc}") from None

    audio_streams = [s for s in info.get("streams", []) if s.get("codec_type") == "audio"]
    if not audio_streams:
        raise AudioInputError("Input file contains no audio streams")

    stream = audio_streams[0]
    fmt = info.get("format", {})
    duration_raw = stream.get("duration") or fmt.get("duration")
    try:
        duration_s = float(duration_raw) if duration_raw is not None else None
    except (TypeError, ValueError):
        duration_s = None

    sample_rate = int(stream["sample_rate"]) if stream.get("sample_rate") else None
    channels = int(stream["channels"]) if stream.get("channels") else None
    bit_rate = int(stream["bit_rate"]) if stream.get("bit_rate") else (
        int(fmt["bit_rate"]) if fmt.get("bit_rate") else None
    )

    if duration_s is not None:
        if duration_s < MIN_DURATION_S:
            raise AudioInputError(f"Audio too short ({duration_s:.3f} s < {MIN_DURATION_S} s)")
        if duration_s > MAX_DURATION_S:
            raise AudioInputError(f"Audio too long ({duration_s:.1f} s > {MAX_DURATION_S} s)")

    return {
        "filename": path.name,
        "file_size_bytes": size_bytes,
        "sha256": _sha256_file(path),
        "format_name": fmt.get("format_name"),
        "codec_name": stream.get("codec_name"),
        "sample_rate_hz": sample_rate,
        "channels": channels,
        "bit_rate_bps": bit_rate,
        "duration_s": round(duration_s, 4) if duration_s is not None else None,
    }


def prepare_audio(path: Path, keep_temp: bool = False) -> PreparedAudio:
    """Validate audio and create native-rate mono WAV + 16 kHz mono WAV copies."""
    path = Path(path).resolve()
    meta = probe_audio(path)
    workdir = Path(tempfile.mkdtemp(prefix="auris-session-"))
    native_wav = workdir / "native_mono.wav"
    mono16k_wav = workdir / "mono_16k.wav"

    try:
        # Preserve native sample rate in uncompressed 16-bit PCM mono WAV for Praat/openSMILE/librosa
        sr = meta.get("sample_rate_hz")
        native_cmd = [FFMPEG, "-y", "-v", "error", "-i", str(path), "-ac", "1", "-c:a", "pcm_s16le"]
        if sr:
            native_cmd += ["-ar", str(sr)]
        native_cmd.append(str(native_wav))
        res1 = subprocess.run(native_cmd, capture_output=True, text=True, timeout=60, check=False)
        if res1.returncode != 0 or not native_wav.is_file():
            raise AudioInputError(f"FFmpeg native decode failed: {res1.stderr.strip()}")

        # 16 kHz mono 16-bit PCM WAV for VAD, STT, accent, expression, embeddings
        cmd16 = [
            FFMPEG, "-y", "-v", "error",
            "-i", str(path),
            "-ac", "1",
            "-ar", "16000",
            "-c:a", "pcm_s16le",
            str(mono16k_wav),
        ]
        res2 = subprocess.run(cmd16, capture_output=True, text=True, timeout=60, check=False)
        if res2.returncode != 0 or not mono16k_wav.is_file():
            raise AudioInputError(f"FFmpeg 16k resample failed: {res2.stderr.strip()}")

        # Fill duration if container lacked it
        if meta.get("duration_s") is None:
            p2 = probe_audio(mono16k_wav)
            meta["duration_s"] = p2.get("duration_s")
            meta["sample_rate_hz"] = meta.get("sample_rate_hz") or 16000
            meta["channels"] = meta.get("channels") or 1

    except Exception:
        shutil.rmtree(workdir, ignore_errors=True)
        raise

    return PreparedAudio(
        input_path=path,
        input_id=meta["sha256"][:16],
        workdir=workdir,
        native_wav=native_wav,
        mono16k_wav=mono16k_wav,
        metadata=meta,
        keep_temp=keep_temp,
    )


def write_temp_audio_bytes(data: bytes, suffix: str = ".wav") -> tuple[Path, Path]:
    """Write uploaded bytes to a temporary directory and return (temp_dir, file_path)."""
    if not data:
        raise AudioInputError("Empty audio payload")
    safe_suffix = suffix if suffix.startswith(".") and len(suffix) <= 8 else ".wav"
    tmp_dir = Path(tempfile.mkdtemp(prefix="auris-upload-"))
    audio_path = tmp_dir / f"upload{safe_suffix}"
    audio_path.write_bytes(data)
    return tmp_dir, audio_path
