"""Modular acoustic, speech, and vocal analysis adapters for Auris.

Each adapter accepts a PreparedAudio object, runs independently with error
isolation, and returns a structured AdapterResult dict. Missing packages,
offline services, or invalid audio never crash the orchestrator.
"""
from __future__ import annotations

import json
import math
import os
import re
import shutil
import subprocess
import threading
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Callable, Dict, List, Optional

from .audio_io import FFMPEG, SOX, PreparedAudio

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
HF_HOME_DEFAULT = NOOBIA / "common" / "runtime" / "models" / "hf"
NEXUS_HEAR_URL = os.environ.get("AURIS_NEXUS_HEAR_URL", "http://127.0.0.1:5052")
TORCH_THREADS = int(os.environ.get("AURIS_TORCH_THREADS", "4"))

_MODEL_LOCK = threading.Lock()
_MODEL_CACHE: Dict[str, Any] = {}
_TORCH_CONFIGURED = False


def _configure_env() -> None:
    global _TORCH_CONFIGURED
    os.environ.setdefault("HF_HOME", str(HF_HOME_DEFAULT))
    if not _TORCH_CONFIGURED:
        try:
            import torch
            torch.set_num_threads(TORCH_THREADS)
        except Exception:
            pass
        _TORCH_CONFIGURED = True


def _finite(val: Any, ndigits: int = 4) -> Optional[float]:
    if val is None:
        return None
    try:
        f = float(val)
    except (TypeError, ValueError):
        return None
    if math.isnan(f) or math.isinf(f):
        return None
    return round(f, ndigits)


@dataclass(frozen=True)
class AdapterMeta:
    name: str
    category: str          # quality | activity | acoustics | transcript | accent | expression | events | embedding
    profile: str           # quick | full
    tool: str
    model: Optional[str]
    license: str
    kind: str              # measurement | classifier | embedding | transcription
    description: str
    runner: Callable[[PreparedAudio], Dict[str, Any]]


def _pkg_version(pkg: str) -> str:
    try:
        from importlib.metadata import version
        return version(pkg)
    except Exception:
        return "unknown"


def _cmd_version(cmd: List[str]) -> str:
    try:
        p = subprocess.run(cmd, capture_output=True, text=True, timeout=5, check=False)
        line = (p.stdout or p.stderr or "").splitlines()[0].strip()
        return line[:120] if line else "unknown"
    except Exception:
        return "unknown"


# ---------------------------------------------------------------------------
# 1. FFmpeg EBU R128 loudness
# ---------------------------------------------------------------------------

def _run_ffmpeg_loudness(audio: PreparedAudio) -> Dict[str, Any]:
    if not Path(FFMPEG).is_file():
        raise FileNotFoundError("ffmpeg not found")
    cmd = [
        FFMPEG, "-nostats", "-i", str(audio.native_wav),
        "-filter_complex", "ebur128=peak=true",
        "-f", "null", "-",
    ]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=30, check=False)
    stderr = proc.stderr or ""

    def _extract(pattern: str) -> Optional[float]:
        matches = re.findall(pattern, stderr)
        return _finite(matches[-1], 2) if matches else None

    lufs = _extract(r"I:\s+(-?\d+(?:\.\d+)?)\s+LUFS")
    lra = _extract(r"LRA:\s+(-?\d+(?:\.\d+)?)\s+LU")
    true_peak = _extract(r"Peak:\s+(-?\d+(?:\.\d+)?)\s+dBFS")
    threshold = _extract(r"Threshold:\s+(-?\d+(?:\.\d+)?)\s+LUFS")

    return {
        "version": _cmd_version([FFMPEG, "-version"]),
        "output": {
            "integrated_loudness_lufs": lufs,
            "loudness_range_lu": lra,
            "true_peak_dbfs": true_peak,
            "threshold_lufs": threshold,
            "methodology": "FFmpeg EBU R128 (ebur128=peak=true) on native-rate mono PCM",
        },
    }


# ---------------------------------------------------------------------------
# 2. SoX & waveform quality (RMS, crest factor, clipping, rough SNR)
# ---------------------------------------------------------------------------

def _run_sox_quality(audio: PreparedAudio) -> Dict[str, Any]:
    import numpy as np
    import soundfile as sf

    data, sr = sf.read(str(audio.native_wav), dtype="float32", always_2d=False)
    if data.ndim > 1:
        data = data.mean(axis=1)
    n_samples = int(data.size)
    if n_samples == 0:
        raise ValueError("Empty waveform")

    abs_data = np.abs(data)
    peak = float(np.max(abs_data))
    rms = float(np.sqrt(np.mean(data ** 2)))
    dc_offset = float(np.mean(data))
    peak_dbfs = 20.0 * math.log10(peak) if peak > 1e-12 else None
    rms_dbfs = 20.0 * math.log10(rms) if rms > 1e-12 else None
    crest_db = (peak_dbfs - rms_dbfs) if (peak_dbfs is not None and rms_dbfs is not None) else None

    # Clipping detection: samples at or above 0.999 full scale
    clipped_samples = int(np.sum(abs_data >= 0.999))
    clipping_ratio = clipped_samples / n_samples

    # Rough SNR estimate from 50 ms frame RMS (90th vs 15th percentile)
    frame_len = max(1, int(sr * 0.05))
    n_frames = n_samples // frame_len
    snr_db = None
    silence_fraction = None
    if n_frames >= 4:
        frames = data[: n_frames * frame_len].reshape(n_frames, frame_len)
        frame_rms = np.sqrt(np.mean(frames ** 2, axis=1))
        sig_lvl = float(np.percentile(frame_rms, 90))
        noise_lvl = float(np.percentile(frame_rms, 15))
        if sig_lvl > 1e-9 and noise_lvl > 1e-9:
            snr_db = 20.0 * math.log10(sig_lvl / noise_lvl)
        elif sig_lvl > 1e-9 and noise_lvl <= 1e-9:
            snr_db = 60.0  # digital silence noise floor (e.g. clean TTS)
        silence_fraction = float(np.mean(frame_rms < 0.005))

    sox_stats: Dict[str, Any] = {}
    if Path(SOX).is_file():
        p = subprocess.run([SOX, str(audio.native_wav), "-n", "stat"], capture_output=True, text=True, timeout=20, check=False)
        for line in (p.stderr or "").splitlines():
            if ":" in line:
                k, v = line.split(":", 1)
                key = k.strip().lower().replace(" ", "_")
                if key in {"rms_amplitude", "maximum_amplitude", "minimum_amplitude", "rough_frequency"}:
                    sox_stats[key] = _finite(v.strip(), 5)

    warnings: List[str] = []
    if clipped_samples > 0:
        warnings.append(f"Clipping detected: {clipped_samples} samples ({clipping_ratio * 100:.3f}%)")
    if rms_dbfs is not None and rms_dbfs < -45.0:
        warnings.append(f"Very quiet signal (RMS {rms_dbfs:.1f} dBFS)")
    if snr_db is not None and snr_db < 10.0:
        warnings.append(f"Low estimated SNR ({snr_db:.1f} dB); acoustic pitch/formants may be noisy")

    return {
        "version": f"soundfile {_pkg_version('soundfile')}, sox {_cmd_version([SOX, '--version'])}",
        "warnings": warnings,
        "output": {
            "sample_rate_hz": sr,
            "sample_count": n_samples,
            "rms_dbfs": _finite(rms_dbfs, 2),
            "peak_dbfs": _finite(peak_dbfs, 2),
            "crest_factor_db": _finite(crest_db, 2),
            "dc_offset": _finite(dc_offset, 6),
            "clipped_samples": clipped_samples,
            "clipping_ratio": _finite(clipping_ratio, 6),
            "clipping_detected": clipped_samples > 0,
            "estimated_snr_db": _finite(snr_db, 2),
            "silence_fraction": _finite(silence_fraction, 4),
            "sox_stat": sox_stats,
        },
    }


# ---------------------------------------------------------------------------
# 3. Silero VAD (speech activity & pause structure)
# ---------------------------------------------------------------------------

def _run_silero_vad(audio: PreparedAudio) -> Dict[str, Any]:
    _configure_env()
    import soundfile as sf
    import torch
    from silero_vad import get_speech_timestamps, load_silero_vad

    with _MODEL_LOCK:
        model = _MODEL_CACHE.get("silero_vad")
        if model is None:
            model = load_silero_vad(onnx=True)
            _MODEL_CACHE["silero_vad"] = model

    wav, sr = sf.read(str(audio.mono16k_wav), dtype="float32")
    if wav.ndim > 1:
        wav = wav.mean(axis=1)
    tensor = torch.from_numpy(wav)
    raw_ts = get_speech_timestamps(tensor, model, sampling_rate=16000, return_seconds=True)

    duration_s = float(len(wav)) / 16000.0
    segments = [
        {
            "start_s": _finite(s["start"], 3),
            "end_s": _finite(s["end"], 3),
            "duration_s": _finite(s["end"] - s["start"], 3),
        }
        for s in raw_ts
    ]
    speech_s = sum(float(s["end"] - s["start"]) for s in raw_ts)
    speech_frac = (speech_s / duration_s) if duration_s > 0 else None
    pause_frac = (1.0 - speech_frac) if speech_frac is not None else None

    # Internal pauses between speech segments
    internal_pauses = []
    for i in range(1, len(raw_ts)):
        gap = float(raw_ts[i]["start"] - raw_ts[i - 1]["end"])
        if gap > 0.05:
            internal_pauses.append(round(gap, 3))

    warnings: List[str] = []
    if speech_s < 0.2:
        warnings.append("Little or no speech detected by Silero VAD")

    return {
        "version": _pkg_version("silero-vad"),
        "warnings": warnings,
        "output": {
            "duration_s": _finite(duration_s, 3),
            "speech_duration_s": _finite(speech_s, 3),
            "speech_fraction": _finite(speech_frac, 4),
            "pause_fraction": _finite(pause_frac, 4),
            "segment_count": len(segments),
            "internal_pause_count": len(internal_pauses),
            "mean_internal_pause_s": _finite(sum(internal_pauses) / len(internal_pauses), 3) if internal_pauses else None,
            "segments": segments,
        },
    }


# ---------------------------------------------------------------------------
# 4. Praat / Parselmouth (F0, formants, jitter, shimmer, HNR)
# ---------------------------------------------------------------------------

def _run_parselmouth(audio: PreparedAudio) -> Dict[str, Any]:
    import numpy as np
    import parselmouth
    from parselmouth.praat import call

    snd = parselmouth.Sound(str(audio.native_wav))
    pitch_floor, pitch_ceiling = 60.0, 500.0
    pitch = call(snd, "To Pitch", 0.0, pitch_floor, pitch_ceiling)
    f0_vals = pitch.selected_array["frequency"]
    voiced_f0 = f0_vals[f0_vals > 0]
    voiced_count = int(voiced_f0.size)
    total_frames = int(f0_vals.size)

    f0_stats: Dict[str, Any] = {
        "units": "Hz",
        "valid_voiced_frames": voiced_count,
        "total_frames": total_frames,
        "voiced_fraction": _finite(voiced_count / total_frames, 4) if total_frames > 0 else None,
        "median_hz": _finite(np.median(voiced_f0), 2) if voiced_count > 0 else None,
        "mean_hz": _finite(np.mean(voiced_f0), 2) if voiced_count > 0 else None,
        "std_hz": _finite(np.std(voiced_f0), 2) if voiced_count > 1 else None,
        "p5_hz": _finite(np.percentile(voiced_f0, 5), 2) if voiced_count >= 5 else None,
        "p95_hz": _finite(np.percentile(voiced_f0, 95), 2) if voiced_count >= 5 else None,
        "min_hz": _finite(np.min(voiced_f0), 2) if voiced_count > 0 else None,
        "max_hz": _finite(np.max(voiced_f0), 2) if voiced_count > 0 else None,
    }

    # Voice quality: jitter, shimmer, HNR
    jitter_local = None
    shimmer_local = None
    hnr_db = None
    if voiced_count >= 5:
        try:
            pp = call(snd, "To PointProcess (periodic, cc)", pitch_floor, pitch_ceiling)
            jitter_local = _finite(call(pp, "Get jitter (local)", 0, 0, 0.0001, 0.02, 1.3), 5)
            shimmer_local = _finite(call([snd, pp], "Get shimmer (local)", 0, 0, 0.0001, 0.02, 1.3, 1.6), 5)
        except Exception:
            pass
        try:
            harmonicity = call(snd, "To Harmonicity (cc)", 0.01, pitch_floor, 0.1, 1.0)
            hnr_vals = harmonicity.values[0]
            valid_hnr = hnr_vals[hnr_vals > -100]
            if valid_hnr.size > 0:
                hnr_db = _finite(np.mean(valid_hnr), 2)
        except Exception:
            pass

    # Formants F1-F4 sampled at voiced pitch times
    formants_out: Dict[str, Any] = {"units": "Hz"}
    try:
        formant_obj = call(snd, "To Formant (burg)", 0.0, 5, 5500, 0.025, 50)
        xs = pitch.xs()
        voiced_times = [float(t) for t, f in zip(xs, f0_vals) if f > 0]
        # Cap sample points for speed on long clips
        if len(voiced_times) > 400:
            step = max(1, len(voiced_times) // 400)
            voiced_times = voiced_times[::step]
        for idx in (1, 2, 3, 4):
            vals = []
            for t in voiced_times:
                v = call(formant_obj, "Get value at time", idx, t, "Hertz", "Linear")
                if v and not math.isnan(v) and v > 0:
                    vals.append(float(v))
            formants_out[f"f{idx}_median_hz"] = _finite(np.median(vals), 1) if vals else None
            formants_out[f"f{idx}_valid_samples"] = len(vals)
    except Exception:
        for idx in (1, 2, 3, 4):
            formants_out[f"f{idx}_median_hz"] = None
            formants_out[f"f{idx}_valid_samples"] = 0

    warnings: List[str] = []
    if voiced_count < 5:
        warnings.append("Too few voiced frames for reliable pitch/jitter/shimmer")

    return {
        "version": _pkg_version("praat-parselmouth"),
        "warnings": warnings,
        "output": {
            "f0": f0_stats,
            "formants": formants_out,
            "jitter_local_ratio": jitter_local,
            "jitter_local_pct": _finite(jitter_local * 100.0, 3) if jitter_local is not None else None,
            "shimmer_local_ratio": shimmer_local,
            "shimmer_local_pct": _finite(shimmer_local * 100.0, 3) if shimmer_local is not None else None,
            "hnr_db": hnr_db,
            "methodology": "Praat (Parselmouth) autocorrelation pitch (60-500 Hz), Burg formants (5500 Hz ceiling), cc HNR",
        },
    }


# ---------------------------------------------------------------------------
# 5. openSMILE eGeMAPSv02
# ---------------------------------------------------------------------------

def _run_opensmile(audio: PreparedAudio) -> Dict[str, Any]:
    import opensmile

    with _MODEL_LOCK:
        smile = _MODEL_CACHE.get("opensmile_egemaps")
        if smile is None:
            smile = opensmile.Smile(
                feature_set=opensmile.FeatureSet.eGeMAPSv02,
                feature_level=opensmile.FeatureLevel.Functionals,
            )
            _MODEL_CACHE["opensmile_egemaps"] = smile

    df = smile.process_file(str(audio.native_wav))
    row = df.iloc[0].to_dict()

    selected_keys = [
        "F0semitoneFrom27.5Hz_sma3nz_amean",
        "F0semitoneFrom27.5Hz_sma3nz_stddevNorm",
        "F0semitoneFrom27.5Hz_sma3nz_percentile20.0",
        "F0semitoneFrom27.5Hz_sma3nz_percentile50.0",
        "F0semitoneFrom27.5Hz_sma3nz_percentile80.0",
        "loudness_sma3_amean",
        "loudness_sma3_stddevNorm",
        "spectralFlux_sma3_amean",
        "alphaRatioV_sma3nz_amean",
        "hammarbergIndexV_sma3nz_amean",
        "slopeV0-500_sma3nz_amean",
        "slopeV500-1500_sma3nz_amean",
        "jitterLocal_sma3nz_amean",
        "shimmerLocaldB_sma3nz_amean",
        "HNRdBACF_sma3nz_amean",
        "VoicedSegmentsPerSec",
        "MeanVoicedSegmentLengthSec",
        "MeanUnvoicedSegmentLength",
    ]
    summary = {k: _finite(row.get(k), 4) for k in selected_keys if k in row}

    return {
        "version": _pkg_version("opensmile"),
        "output": {
            "feature_set": "eGeMAPSv02",
            "total_features": len(row),
            "summary": summary,
        },
    }


# ---------------------------------------------------------------------------
# 6. librosa spectral & temporal features
# ---------------------------------------------------------------------------

def _run_librosa(audio: PreparedAudio) -> Dict[str, Any]:
    import librosa
    import numpy as np
    import soundfile as sf

    y, sr = sf.read(str(audio.native_wav), dtype="float32")
    if y.ndim > 1:
        y = y.mean(axis=1)
    if y.size < 512:
        raise ValueError("Waveform too short for spectral analysis")

    centroid = librosa.feature.spectral_centroid(y=y, sr=sr)[0]
    rolloff = librosa.feature.spectral_rolloff(y=y, sr=sr, roll_percent=0.85)[0]
    bandwidth = librosa.feature.spectral_bandwidth(y=y, sr=sr)[0]
    flatness = librosa.feature.spectral_flatness(y=y)[0]
    zcr = librosa.feature.zero_crossing_rate(y=y)[0]
    mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=13)

    y_harm, y_perc = librosa.effects.hpss(y)
    harm_e = float(np.mean(y_harm ** 2))
    perc_e = float(np.mean(y_perc ** 2))
    hpr = (harm_e / perc_e) if perc_e > 1e-12 else None

    onsets = librosa.onset.onset_detect(y=y, sr=sr, units="time")
    dur_s = float(y.size) / float(sr)
    onset_rate = (len(onsets) / dur_s) if dur_s > 0 else None

    return {
        "version": _pkg_version("librosa"),
        "output": {
            "sample_rate_hz": sr,
            "spectral_centroid_hz": {"mean": _finite(np.mean(centroid), 1), "median": _finite(np.median(centroid), 1)},
            "spectral_rolloff85_hz": {"mean": _finite(np.mean(rolloff), 1), "median": _finite(np.median(rolloff), 1)},
            "spectral_bandwidth_hz": {"mean": _finite(np.mean(bandwidth), 1)},
            "spectral_flatness": {"mean": _finite(np.mean(flatness), 5)},
            "zero_crossing_rate": {"mean": _finite(np.mean(zcr), 5)},
            "harmonic_to_percussive_ratio": _finite(hpr, 3),
            "onset_rate_per_sec": _finite(onset_rate, 2),
            "mfcc_means": [_finite(v, 3) for v in np.mean(mfcc, axis=1)],
        },
    }


# ---------------------------------------------------------------------------
# 6b. General sound analysis (loudness over time, onsets, pitch/hum, spectrum)
# ---------------------------------------------------------------------------

def _run_sound_analysis(audio: PreparedAudio) -> Dict[str, Any]:
    import librosa
    import numpy as np
    from scipy.ndimage import median_filter
    from scipy.signal import find_peaks, welch
    import soundfile as sf

    y, sr = sf.read(str(audio.native_wav), dtype="float32")
    if y.ndim > 1:
        y = y.mean(axis=1)
    if y.size < 256:
        raise ValueError("Waveform too short for general sound analysis")

    dur_s = float(y.size) / float(sr)

    # 1. Loudness over time (compact RMS dBFS envelope, up to 24 bins)
    bin_s = max(0.25, round(dur_s / 24.0, 2)) if dur_s > 6.0 else 0.25
    bin_n = max(1, int(round(bin_s * sr)))
    points: List[Dict[str, float]] = []
    rms_vals: List[float] = []
    for start in range(0, y.size, bin_n):
        seg = y[start:start + bin_n]
        if seg.size == 0:
            continue
        rms = float(np.sqrt(np.mean(seg * seg)))
        db = 20.0 * float(np.log10(max(rms, 1e-5)))
        db_r = round(max(-96.0, db), 1)
        rms_vals.append(db_r)
        points.append({"t_s": round(start / float(sr), 2), "rms_dbfs": db_r})

    min_db = round(min(rms_vals), 1) if rms_vals else -96.0
    max_db = round(max(rms_vals), 1) if rms_vals else -96.0
    mean_db = round(float(np.mean(rms_vals)), 1) if rms_vals else -96.0
    dyn_range = round(max(0.0, max_db - min_db), 1)
    peak_idx = int(np.argmax(rms_vals)) if rms_vals else 0
    peak_t_s = points[peak_idx]["t_s"] if points else 0.0
    active_thresh = max(mean_db - 15.0, -55.0)
    active_frac = round(sum(1 for v in rms_vals if v > active_thresh) / max(1, len(rms_vals)), 3)

    # 2. Onsets (transients / rhythm)
    onset_times_raw = librosa.onset.onset_detect(y=y, sr=sr, units="time")
    onset_times = [round(float(t), 2) for t in onset_times_raw[:50]]
    onset_count = int(len(onset_times_raw))
    onset_rate = _finite(onset_count / dur_s, 2) if dur_s > 0 else 0.0
    median_ioi = None
    regularity = "none"
    if onset_count == 1:
        regularity = "single"
    elif onset_count >= 2:
        iois = np.diff(onset_times_raw)
        median_ioi = _finite(np.median(iois), 3)
        mean_ioi = float(np.mean(iois))
        cv = float(np.std(iois) / mean_ioi) if mean_ioi > 1e-6 else 1.0
        if cv < 0.25:
            regularity = "steady"
        elif cv < 0.55:
            regularity = "moderate"
        else:
            regularity = "irregular"

    # 3. High-resolution Welch PSD for spectrum bands, dominant peaks, and mains hum
    nperseg = min(int(y.size), 8192)
    freqs, psd = welch(y, fs=sr, nperseg=nperseg)
    psd_db = 10.0 * np.log10(np.maximum(psd, 1e-18))
    floor_db = median_filter(psd_db, size=min(41, max(5, (psd_db.size // 8) | 1)))
    prom_db = psd_db - floor_db

    # Frequency bands
    total_e = float(np.sum(psd[freqs >= 20.0])) or 1e-18
    band_defs = [
        ("sub_bass_20_80hz", 20.0, 80.0),
        ("bass_80_250hz", 80.0, 250.0),
        ("low_mid_250_1000hz", 250.0, 1000.0),
        ("mid_1000_4000hz", 1000.0, 4000.0),
        ("high_4000hz_plus", 4000.0, float(sr) / 2.0 + 1.0),
    ]
    bands_pct: Dict[str, float] = {}
    for bname, lo, hi in band_defs:
        mask = (freqs >= lo) & (freqs < hi)
        be = float(np.sum(psd[mask])) if np.any(mask) else 0.0
        bands_pct[bname] = round(100.0 * be / total_e, 1)

    # Dominant tonal peaks (>= 25 Hz, >= 6 dB above local floor, >= 15 Hz apart)
    df = float(freqs[1] - freqs[0]) if freqs.size > 1 else 1.0
    min_dist = max(1, int(round(15.0 / max(df, 1e-6))))
    pk_idx, _ = find_peaks(prom_db, height=6.0, distance=min_dist)
    pk_list = [
        (float(prom_db[i]), float(freqs[i]))
        for i in pk_idx
        if float(freqs[i]) >= 25.0
    ]
    pk_list.sort(key=lambda item: item[0], reverse=True)
    dominant_peaks = [{"hz": round(hz, 1), "prominence_db": round(pr, 1)} for pr, hz in pk_list[:5]]

    # Mains hum check (50 Hz vs 60 Hz + harmonics)
    def _hum_score(base_hz: float) -> Tuple[float, float]:
        harm_proms = []
        for mult in (1, 2, 3, 4):
            target = base_hz * mult
            mask = (freqs >= target - 2.5) & (freqs <= target + 2.5)
            harm_proms.append(float(np.max(prom_db[mask])) if np.any(mask) else 0.0)
        fund_or_2nd = max(harm_proms[0], harm_proms[1])
        total_prom = sum(max(0.0, p) for p in harm_proms)
        return fund_or_2nd, total_prom

    f50, s50 = _hum_score(50.0)
    f60, s60 = _hum_score(60.0)
    hum_detected = False
    hum_hz: Optional[int] = None
    hum_prom: Optional[float] = None
    if f50 >= 8.0 and s50 >= 10.0 and s50 >= s60:
        hum_detected, hum_hz, hum_prom = True, 50, round(f50, 1)
    elif f60 >= 8.0 and s60 >= 10.0:
        hum_detected, hum_hz, hum_prom = True, 60, round(f60, 1)

    # General pitch estimate (YIN on non-silent audio, fallback to strongest tonal peak)
    dominant_pitch_hz: Optional[float] = None
    if max_db > -55.0 and y.size >= 1024:
        try:
            f0_seq = librosa.yin(y, fmin=40.0, fmax=min(4000.0, sr / 2.2), sr=sr)
            frame_rms = librosa.feature.rms(y=y)[0]
            n_min = min(f0_seq.size, frame_rms.size)
            active_f0 = f0_seq[:n_min][frame_rms[:n_min] > max(1e-4, float(np.max(frame_rms)) * 0.15)]
            active_f0 = active_f0[np.isfinite(active_f0)]
            if active_f0.size >= 3 and (not dominant_peaks or dominant_peaks[0]["prominence_db"] >= 8.0):
                dominant_pitch_hz = _finite(np.median(active_f0), 1)
        except Exception:  # noqa: BLE001
            pass
    if dominant_pitch_hz is None and dominant_peaks and dominant_peaks[0]["prominence_db"] >= 10.0:
        dominant_pitch_hz = dominant_peaks[0]["hz"]

    # 4. Spectral shape + MFCCs (for general clip comparison)
    centroid = librosa.feature.spectral_centroid(y=y, sr=sr)[0]
    rolloff = librosa.feature.spectral_rolloff(y=y, sr=sr, roll_percent=0.85)[0]
    bandwidth = librosa.feature.spectral_bandwidth(y=y, sr=sr)[0]
    flatness = librosa.feature.spectral_flatness(y=y)[0]
    zcr = librosa.feature.zero_crossing_rate(y=y)[0]
    mfcc = librosa.feature.mfcc(y=y, sr=sr, n_mfcc=13)
    y_harm, y_perc = librosa.effects.hpss(y)
    harm_e = float(np.mean(y_harm ** 2))
    perc_e = float(np.mean(y_perc ** 2))
    hpr = _finite((harm_e / perc_e) if perc_e > 1e-12 else None, 3)

    flat_mean = _finite(np.mean(flatness), 5)
    character: List[str] = []
    if max_db < -48.0:
        character.append("very-quiet")
    elif mean_db < -35.0:
        character.append("quiet")
    if hum_detected and hum_hz:
        character.append(f"{hum_hz}hz-hum")
    if (flat_mean is not None and flat_mean < 0.03) or (dominant_peaks and dominant_peaks[0]["prominence_db"] >= 15.0):
        character.append("tonal")
    elif flat_mean is not None and flat_mean >= 0.25:
        character.append("broadband-noise")
    if (onset_rate is not None and onset_rate >= 1.5) or (hpr is not None and hpr < 0.5):
        character.append("impulsive")
    elif dyn_range < 8.0 and (onset_rate is None or onset_rate < 0.5):
        character.append("steady")
    elif dyn_range >= 15.0:
        character.append("varying-loudness")

    return {
        "version": _pkg_version("librosa"),
        "output": {
            "duration_s": round(dur_s, 2),
            "sample_rate_hz": sr,
            "loudness_envelope": {
                "bin_s": bin_s,
                "points": points,
                "min_dbfs": min_db,
                "mean_dbfs": mean_db,
                "max_dbfs": max_db,
                "dynamic_range_db": dyn_range,
                "peak_t_s": peak_t_s,
                "active_fraction": active_frac,
            },
            "onsets": {
                "count": onset_count,
                "rate_per_sec": onset_rate,
                "times_s": onset_times,
                "median_ioi_s": median_ioi,
                "regularity": regularity,
            },
            "tones_and_hum": {
                "dominant_peaks_hz": dominant_peaks,
                "dominant_pitch_hz": dominant_pitch_hz,
                "hum_detected": hum_detected,
                "hum_hz": hum_hz,
                "hum_prominence_db": hum_prom,
            },
            "spectrum": {
                "bands_pct": bands_pct,
                "spectral_centroid_hz": {"mean": _finite(np.mean(centroid), 1), "median": _finite(np.median(centroid), 1)},
                "spectral_rolloff85_hz": {"mean": _finite(np.mean(rolloff), 1), "median": _finite(np.median(rolloff), 1)},
                "spectral_bandwidth_hz": {"mean": _finite(np.mean(bandwidth), 1)},
                "spectral_flatness": {"mean": flat_mean},
                "zero_crossing_rate": {"mean": _finite(np.mean(zcr), 5)},
                "harmonic_to_percussive_ratio": hpr,
                "mfcc_means": [_finite(v, 3) for v in np.mean(mfcc, axis=1)],
            },
            "character": character,
        },
    }


# ---------------------------------------------------------------------------
# 7. Existing Noobia nexus_hear (:5052) -> Whisper STT + AST AudioSet events
# ---------------------------------------------------------------------------

def _run_nexus_hear(audio: PreparedAudio) -> Dict[str, Any]:
    import numpy as np
    import soundfile as sf

    wav, sr = sf.read(str(audio.mono16k_wav), dtype="int16")
    if wav.ndim > 1:
        wav = wav[:, 0]
    if wav.size < 8000:
        return {
            "version": "nexus_hear/5052",
            "status": "skipped",
            "warnings": ["Audio shorter than 0.5 s minimum for nexus_hear"],
            "output": None,
        }

    # nexus_hear accepts 0.5..15.0 s per request; chunk longer files into 14 s windows
    chunk_samples = 14 * 16000
    chunks = [wav[i : i + chunk_samples] for i in range(0, wav.size, chunk_samples)]
    if len(chunks) > 1 and chunks[-1].size < 8000:
        chunks[-2] = np.concatenate([chunks[-2], chunks[-1]])
        chunks.pop()

    transcripts: List[str] = []
    languages: Dict[str, int] = {}
    sound_scores: Dict[str, float] = {}
    speech_scores: List[float] = []

    for idx, ch in enumerate(chunks[:6]):  # cap to ~84s to keep latency bounded
        req = urllib.request.Request(
            f"{NEXUS_HEAR_URL}/hear?rate=16000",
            data=ch.tobytes(),
            headers={"Content-Type": "application/octet-stream"},
            method="POST",
        )
        try:
            with urllib.request.urlopen(req, timeout=45) as resp:
                body = json.loads(resp.read().decode("utf-8"))
        except (urllib.error.URLError, TimeoutError, OSError) as exc:
            return {
                "version": "nexus_hear/5052",
                "status": "skipped",
                "error": f"nexus_hear unreachable at {NEXUS_HEAR_URL}: {exc}",
                "output": None,
            }

        txt = (body.get("speech") or "").strip()
        if txt:
            transcripts.append(txt)
        lang = body.get("language")
        if lang:
            languages[lang] = languages.get(lang, 0) + 1
        if body.get("speech_score") is not None:
            speech_scores.append(float(body["speech_score"]))
        for s in body.get("sounds") or []:
            lbl = s.get("label")
            sc = float(s.get("score", 0.0))
            if lbl and sc > sound_scores.get(lbl, 0.0):
                sound_scores[lbl] = sc

    top_lang = max(languages.items(), key=lambda kv: kv[1])[0] if languages else None
    top_sounds = [
        {"label": k, "score": _finite(v, 4)}
        for k, v in sorted(sound_scores.items(), key=lambda kv: kv[1], reverse=True)[:10]
    ]
    full_text = " ".join(transcripts).strip()
    word_count = len(full_text.split()) if full_text else 0

    return {
        "version": "nexus_hear/5052 (whisper-small + ast-audioset)",
        "output": {
            "text": full_text,
            "word_count": word_count,
            "language": top_lang,
            "speech_score": _finite(max(speech_scores), 4) if speech_scores else None,
            "sounds": top_sounds,
            "chunks_analysed": min(len(chunks), 6),
        },
    }


# ---------------------------------------------------------------------------
# 8. Accent classification (ylacombe/accent-classifier — 28 accents incl. Scottish)
# ---------------------------------------------------------------------------

def _load_hf_audio_classifier(model_id: str):
    _configure_env()
    with _MODEL_LOCK:
        cached = _MODEL_CACHE.get(model_id)
        if cached is not None:
            return cached
        from transformers import AutoFeatureExtractor, AutoModelForAudioClassification
        fe = AutoFeatureExtractor.from_pretrained(model_id)
        model = AutoModelForAudioClassification.from_pretrained(model_id).eval()
        _MODEL_CACHE[model_id] = (fe, model)
        return fe, model


def _run_hf_audio_classifier(audio: PreparedAudio, model_id: str, top_k: int = 5, max_s: float = 20.0) -> Dict[str, Any]:
    import soundfile as sf
    import torch

    wav, sr = sf.read(str(audio.mono16k_wav), dtype="float32")
    if wav.ndim > 1:
        wav = wav.mean(axis=1)
    max_samples = int(max_s * 16000)
    if wav.size > max_samples:
        wav = wav[:max_samples]
    if wav.size < 4000:
        return {
            "version": _pkg_version("transformers"),
            "status": "skipped",
            "warnings": ["Audio shorter than 0.25 s; skipped neural classifier"],
            "output": None,
        }

    fe, model = _load_hf_audio_classifier(model_id)
    inputs = fe(wav, sampling_rate=16000, return_tensors="pt", padding=True)
    with torch.no_grad():
        logits = model(**inputs).logits[0]
        probs = torch.softmax(logits, dim=-1).cpu().numpy()

    id2label = model.config.id2label
    ranked = sorted(
        [(str(id2label.get(i, id2label.get(str(i), f"label_{i}"))), float(p)) for i, p in enumerate(probs)],
        key=lambda kv: kv[1],
        reverse=True,
    )
    top = [{"label": lbl, "score": _finite(sc, 4)} for lbl, sc in ranked[:top_k]]
    return {
        "version": f"transformers {_pkg_version('transformers')}",
        "output": {
            "model_id": model_id,
            "top_predictions": top,
            "label_count": len(ranked),
            "note": "Model softmax scores, not calibrated probabilities.",
        },
    }


def _run_accent_ylacombe(audio: PreparedAudio) -> Dict[str, Any]:
    res = _run_hf_audio_classifier(audio, "ylacombe/accent-classifier", top_k=6, max_s=20.0)
    if res.get("output"):
        res["output"]["covers_scottish"] = True
    return res


def _run_accent_english5(audio: PreparedAudio) -> Dict[str, Any]:
    res = _run_hf_audio_classifier(audio, "dima806/english_accents_classification", top_k=5, max_s=20.0)
    if res.get("output"):
        res["output"]["covers_scottish"] = False
    return res


# ---------------------------------------------------------------------------
# 9. Vocal expression (superb/wav2vec2-base-superb-er)
# ---------------------------------------------------------------------------

_SUPERB_ER_LABELS = {
    "neu": "neutral",
    "hap": "happy_or_upbeat",
    "ang": "intense_or_angry",
    "sad": "subdued_or_sad",
}


def _run_expression_superb(audio: PreparedAudio) -> Dict[str, Any]:
    res = _run_hf_audio_classifier(audio, "superb/wav2vec2-base-superb-er", top_k=4, max_s=20.0)
    if res.get("output"):
        for item in res["output"]["top_predictions"]:
            item["display_label"] = _SUPERB_ER_LABELS.get(item["label"], item["label"])
        res["output"]["note"] = (
            "Estimated vocal expression from acoustic patterns only; "
            "does not infer actual inner emotion or mental state."
        )
    return res


# ---------------------------------------------------------------------------
# 10. Voice embedding (microsoft/wavlm-base-plus-sv) for comparison ONLY
# ---------------------------------------------------------------------------

def _run_speaker_embedding(audio: PreparedAudio) -> Dict[str, Any]:
    _configure_env()
    import numpy as np
    import soundfile as sf
    import torch

    wav, sr = sf.read(str(audio.mono16k_wav), dtype="float32")
    if wav.ndim > 1:
        wav = wav.mean(axis=1)
    if wav.size > 20 * 16000:
        wav = wav[: 20 * 16000]
    if wav.size < 8000:
        return {
            "version": _pkg_version("transformers"),
            "status": "skipped",
            "warnings": ["Audio shorter than 0.5 s; skipped voice embedding"],
            "output": None,
        }

    model_id = "microsoft/wavlm-base-plus-sv"
    with _MODEL_LOCK:
        cached = _MODEL_CACHE.get(model_id)
        if cached is None:
            from transformers import AutoFeatureExtractor, WavLMForXVector
            fe = AutoFeatureExtractor.from_pretrained(model_id)
            model = WavLMForXVector.from_pretrained(model_id).eval()
            _MODEL_CACHE[model_id] = (fe, model)
        else:
            fe, model = cached

    inputs = fe(wav, sampling_rate=16000, return_tensors="pt", padding=True)
    with torch.no_grad():
        emb = model(**inputs).embeddings[0].cpu().numpy()
    norm = float(np.linalg.norm(emb))
    if norm > 0:
        emb = emb / norm

    return {
        "version": f"transformers {_pkg_version('transformers')}",
        "output": {
            "model_id": model_id,
            "dimensions": int(emb.size),
            "l2_normalized": True,
            "vector": [round(float(x), 6) for x in emb],
            "note": "For authorized acoustic voice comparison only; never for identifying unknown humans.",
        },
    }


# ---------------------------------------------------------------------------
# Registry
# ---------------------------------------------------------------------------

ADAPTERS: Dict[str, AdapterMeta] = {
    "ffmpeg_loudness": AdapterMeta(
        name="ffmpeg_loudness",
        category="quality",
        profile="quick",
        tool="ffmpeg",
        model="ebur128",
        license="LGPL/GPL (system binary)",
        kind="measurement",
        description="EBU R128 integrated loudness (LUFS), true peak, and loudness range",
        runner=_run_ffmpeg_loudness,
    ),
    "sox_quality": AdapterMeta(
        name="sox_quality",
        category="quality",
        profile="quick",
        tool="soundfile+sox",
        model="waveform-stats",
        license="BSD-3 / GPL-2 (sox)",
        kind="measurement",
        description="RMS, peak dBFS, crest factor, clipping count, rough SNR, and silence fraction",
        runner=_run_sox_quality,
    ),
    "silero_vad": AdapterMeta(
        name="silero_vad",
        category="activity",
        profile="quick",
        tool="silero-vad",
        model="silero_vad_onnx",
        license="MIT",
        kind="classifier",
        description="Speech activity detection, speech duration, and pause structure",
        runner=_run_silero_vad,
    ),
    "parselmouth_acoustics": AdapterMeta(
        name="parselmouth_acoustics",
        category="acoustics",
        profile="quick",
        tool="praat-parselmouth",
        model="praat-ac-burg",
        license="GPL-3.0",
        kind="measurement",
        description="Fundamental frequency (F0), F1-F4 formants, jitter, shimmer, and HNR",
        runner=_run_parselmouth,
    ),
    "opensmile_egemaps": AdapterMeta(
        name="opensmile_egemaps",
        category="acoustics",
        profile="quick",
        tool="opensmile",
        model="eGeMAPSv02",
        license="audEERING Open Source (non-commercial/research)",
        kind="measurement",
        description="88 eGeMAPSv02 acoustic descriptors (pitch, loudness, spectral slope, voice quality)",
        runner=_run_opensmile,
    ),
    "librosa_spectral": AdapterMeta(
        name="librosa_spectral",
        category="acoustics",
        profile="quick",
        tool="librosa",
        model="stft-hpss-mfcc",
        license="ISC",
        kind="measurement",
        description="Spectral centroid, rolloff, bandwidth, flatness, ZCR, HPR, onset rate, MFCCs",
        runner=_run_librosa,
    ),
    "sound_analysis": AdapterMeta(
        name="sound_analysis",
        category="sound",
        profile="sound",
        tool="librosa+scipy",
        model="welch-onset-envelope-mfcc",
        license="ISC + BSD-3",
        kind="measurement",
        description="General sound analysis: loudness envelope over time, onset timestamps/rhythm, dominant peaks & 50/60 Hz mains hum, spectrum bands, and MFCC timbre",
        runner=_run_sound_analysis,
    ),
    "nexus_hear": AdapterMeta(
        name="nexus_hear",
        category="transcript",
        profile="quick",
        tool="nexus_hear",
        model="whisper-small + ast-audioset",
        license="MIT (Whisper) + BSD-3 (AST)",
        kind="transcription",
        description="Speech-to-text, spoken language, and 527 AudioSet sound events via nexus_hear (:5052)",
        runner=_run_nexus_hear,
    ),
    "accent_english5": AdapterMeta(
        name="accent_english5",
        category="accent",
        profile="full",
        tool="transformers",
        model="dima806/english_accents_classification",
        license="Apache-2.0",
        kind="classifier",
        description="Lightweight 5-class English accent classifier (us, england, indian, australia, canada; no Scottish class)",
        runner=_run_accent_english5,
    ),
    "accent_ylacombe": AdapterMeta(
        name="accent_ylacombe",
        category="accent",
        profile="full",
        tool="transformers",
        model="ylacombe/accent-classifier",
        license="CC-BY-NC-4.0",
        kind="classifier",
        description="28-class English accent classifier (includes Scottish, Irish, English, Welsh, American; 3.86 GB optional checkpoint)",
        runner=_run_accent_ylacombe,
    ),
    "expression_superb": AdapterMeta(
        name="expression_superb",
        category="expression",
        profile="full",
        tool="transformers",
        model="superb/wav2vec2-base-superb-er",
        license="Apache-2.0",
        kind="classifier",
        description="Estimated vocal expression (neutral, happy/upbeat, intense/angry, subdued/sad)",
        runner=_run_expression_superb,
    ),
    "speaker_embedding": AdapterMeta(
        name="speaker_embedding",
        category="embedding",
        profile="full",
        tool="transformers",
        model="microsoft/wavlm-base-plus-sv",
        license="MIT / Microsoft UniLM",
        kind="embedding",
        description="512-dim L2-normalized voice embedding for acoustic similarity comparison only",
        runner=_run_speaker_embedding,
    ),
}


def list_adapters() -> List[Dict[str, Any]]:
    return [
        {
            "name": m.name,
            "category": m.category,
            "profile": m.profile,
            "tool": m.tool,
            "model": m.model,
            "license": m.license,
            "kind": m.kind,
            "description": m.description,
        }
        for m in ADAPTERS.values()
    ]


def run_adapter(name: str, audio: PreparedAudio) -> Dict[str, Any]:
    """Execute one adapter safely and return a normalized AdapterResult dict."""
    meta = ADAPTERS.get(name)
    if meta is None:
        return {
            "adapter": name,
            "tool": None,
            "model": None,
            "version": None,
            "license": None,
            "kind": None,
            "status": "error",
            "runtime_ms": 0,
            "output": None,
            "error": f"Unknown adapter: {name}",
            "warnings": [],
        }

    t0 = time.monotonic()
    try:
        res = meta.runner(audio)
        elapsed_ms = int((time.monotonic() - t0) * 1000)
        return {
            "adapter": meta.name,
            "category": meta.category,
            "tool": meta.tool,
            "model": meta.model,
            "version": res.get("version"),
            "license": meta.license,
            "kind": meta.kind,
            "status": res.get("status", "ok"),
            "runtime_ms": elapsed_ms,
            "output": res.get("output"),
            "error": res.get("error"),
            "warnings": list(res.get("warnings") or []),
        }
    except ImportError as exc:
        return {
            "adapter": meta.name,
            "category": meta.category,
            "tool": meta.tool,
            "model": meta.model,
            "version": None,
            "license": meta.license,
            "kind": meta.kind,
            "status": "skipped",
            "runtime_ms": int((time.monotonic() - t0) * 1000),
            "output": None,
            "error": f"Missing package: {exc}",
            "warnings": [],
        }
    except Exception as exc:  # noqa: BLE001
        return {
            "adapter": meta.name,
            "category": meta.category,
            "tool": meta.tool,
            "model": meta.model,
            "version": None,
            "license": meta.license,
            "kind": meta.kind,
            "status": "error",
            "runtime_ms": int((time.monotonic() - t0) * 1000),
            "output": None,
            "error": f"{type(exc).__name__}: {exc}",
            "warnings": [],
        }
