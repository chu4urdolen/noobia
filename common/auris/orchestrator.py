"""Auris orchestrator: run adapters, assemble reports, compare voices, and audition TTS."""
from __future__ import annotations

import json
import math
import os
import tempfile
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, Iterable, List, Optional, Sequence

from . import SCHEMA_VERSION, __version__
from .adapters import ADAPTERS, run_adapter
from .audio_io import PreparedAudio, prepare_audio

NEXUS_VOICE_URL = os.environ.get("AURIS_NEXUS_VOICE_URL", "http://127.0.0.1:5053")

# Friendly aliases for Piper voices installed on nexus_voice (:5053)
VOICE_ALIASES: Dict[str, str] = {
    "scottish": "en_GB-alba-medium",
    "alba": "en_GB-alba-medium",
    "iris": "en_GB-alba-medium",
    "english": "en_GB-southern_english_female-low",
    "southern_english": "en_GB-southern_english_female-low",
    "british": "en_GB-southern_english_female-low",
    "us": "en_US-lessac-medium",
    "lessac": "en_US-lessac-medium",
    "hfc": "en_US-hfc_female-medium",
    "ljspeech": "en_US-ljspeech-medium",
}

NONVERBAL_HINTS = {
    "laughter", "giggle", "chuckle, chortle", "cough", "throat clearing",
    "sneeze", "sigh", "gasp", "singing", "humming", "whispering", "screaming",
    "crying, sobbing", "applause", "music",
}


def _now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


SOUND_PROFILE_ADAPTERS = ("ffmpeg_loudness", "sox_quality", "sound_analysis", "nexus_hear")


def select_adapters(profile: str = "full", requested: Optional[Sequence[str]] = None) -> List[str]:
    if requested:
        return [a.strip() for a in requested if a.strip()]
    if profile == "quick":
        return [name for name, m in ADAPTERS.items() if m.profile == "quick"]
    if profile == "full":
        return [name for name, m in ADAPTERS.items() if m.profile in ("quick", "full")]
    if profile == "sound":
        return [name for name in SOUND_PROFILE_ADAPTERS if name in ADAPTERS]
    raise ValueError(f"Unknown profile '{profile}'; choose 'quick', 'full', or 'sound'")


def _build_description(report: Dict[str, Any]) -> Dict[str, Any]:
    """Deterministic acoustic summary from measured features and classifiers."""
    parts: List[str] = []
    f0 = (report.get("acoustics") or {}).get("f0") or {}
    med = f0.get("median_hz")
    p5, p95 = f0.get("p5_hz"), f0.get("p95_hz")
    if med is not None:
        if med < 130:
            reg = "low-pitched"
        elif med < 185:
            reg = "mid-register"
        elif med < 250:
            reg = "bright mid-high register"
        else:
            reg = "high-pitched"
        if p5 is not None and p95 is not None:
            span = p95 - p5
            if span < 45:
                var = "steady pitch"
            elif span < 120:
                var = "moderate pitch movement"
            else:
                var = "expressive pitch range"
            parts.append(f"{reg} voice ({med:.0f} Hz median) with {var} ({p5:.0f}-{p95:.0f} Hz)")
        else:
            parts.append(f"{reg} voice ({med:.0f} Hz median)")

    wpm = (report.get("transcript") or {}).get("speech_rate_wpm")
    if wpm is not None:
        if wpm < 115:
            pace = "measured, unhurried pace"
        elif wpm < 170:
            pace = "conversational pace"
        else:
            pace = "brisk pace"
        parts.append(f"{pace} (~{wpm:.0f} wpm)")

    hnr = (report.get("acoustics") or {}).get("hnr_db")
    if hnr is not None:
        if hnr >= 14:
            parts.append(f"clear vocal tone (HNR {hnr:.1f} dB)")
        elif hnr >= 8:
            parts.append(f"moderately clear tone (HNR {hnr:.1f} dB)")
        else:
            parts.append(f"breathy or noisy signal (HNR {hnr:.1f} dB)")

    expr = (report.get("expression") or {}).get("classifiers") or []
    if expr and expr[0].get("top_predictions"):
        top_e = expr[0]["top_predictions"][0]
        parts.append(f"expression leans {top_e.get('display_label', top_e['label'])} ({top_e['score']:.2f})")

    accents = (report.get("accents") or {}).get("classifiers") or []
    if accents and accents[0].get("top_predictions"):
        top_a = accents[0]["top_predictions"][0]
        parts.append(f"top accent signal: {top_a['label']} ({top_a['score']:.2f})")

    sound = report.get("sound") or {}
    if sound and (report.get("profile") == "sound" or med is None):
        s_parts: List[str] = []
        sounds = (report.get("events") or {}).get("all_sounds") or []
        if sounds:
            top_ev = ", ".join(f"{e['label']} ({e['score']:.2f})" for e in sounds[:3])
            s_parts.append(f"likely sounds: {top_ev}")
        chars = sound.get("character") or []
        if chars:
            s_parts.append(f"character: {', '.join(chars)}")
        env = sound.get("loudness_envelope") or {}
        if env.get("mean_dbfs") is not None:
            s_parts.append(
                f"loudness {env['mean_dbfs']:.1f} dBFS mean (range {env.get('min_dbfs')}..{env.get('max_dbfs')} dBFS, peak at {env.get('peak_t_s')}s)"
            )
        ons = sound.get("onsets") or {}
        if ons.get("count") is not None:
            s_parts.append(f"{ons['count']} onsets ({ons.get('rate_per_sec', 0)}/s, {ons.get('regularity', 'none')})")
        th = sound.get("tones_and_hum") or {}
        if th.get("hum_detected"):
            s_parts.append(f"{th['hum_hz']} Hz mains hum (+{th.get('hum_prominence_db')} dB)")
        elif th.get("dominant_pitch_hz") is not None:
            s_parts.append(f"dominant pitch ~{th['dominant_pitch_hz']:.1f} Hz")
        elif th.get("dominant_peaks_hz"):
            pk0 = th["dominant_peaks_hz"][0]
            s_parts.append(f"strongest spectral peak {pk0['hz']:.1f} Hz (+{pk0['prominence_db']:.1f} dB)")
        bands = (sound.get("spectrum") or {}).get("bands_pct") or {}
        if bands:
            top_b = max(bands.items(), key=lambda kv: kv[1])
            s_parts.append(f"most energy in {top_b[0]} ({top_b[1]:.1f}%)")
        if s_parts:
            return {
                "kind": "generated_summary",
                "method": "deterministic_sound_synthesis",
                "text": "; ".join(s_parts),
                "audio_llm_status": "not_loaded (RTX 5090 reserved for Qwen; optional local audio-LLM adapter can be enabled later)",
            }

    summary = "; ".join(parts) if parts else "Insufficient speech features for acoustic summary."
    return {
        "kind": "generated_summary",
        "method": "deterministic_acoustic_synthesis",
        "text": summary,
        "audio_llm_status": "not_loaded (RTX 5090 reserved for Qwen; optional local audio-LLM adapter can be enabled later)",
    }


def analyse_audio(
    audio_path: str | Path,
    *,
    profile: str = "full",
    adapters: Optional[Sequence[str]] = None,
    keep_temp: bool = False,
    captured_at: Optional[str] = None,
    synthetic_hint: bool = False,
    include_embedding_vector: bool = False,
) -> Dict[str, Any]:
    """Run enabled Auris adapters on one audio file and return the consolidated report."""
    selected = select_adapters(profile=profile, requested=adapters)
    prepared: PreparedAudio = prepare_audio(Path(audio_path), keep_temp=keep_temp)
    warnings: List[str] = []
    if synthetic_hint:
        warnings.append("Synthetic speech (TTS); accent and expression classifiers are not calibrated for TTS.")

    results_by_name: Dict[str, Dict[str, Any]] = {}
    adapter_results: List[Dict[str, Any]] = []

    try:
        for name in selected:
            res = run_adapter(name, prepared)
            results_by_name[name] = res
            # Keep raw 512-float embedding out of adapter_results unless explicitly requested
            stored = dict(res)
            if name == "speaker_embedding" and not include_embedding_vector and isinstance(res.get("output"), dict):
                out_copy = dict(res["output"])
                out_copy.pop("vector", None)
                stored["output"] = out_copy
            adapter_results.append(stored)
            for w in res.get("warnings") or []:
                warnings.append(f"[{name}] {w}")
    finally:
        prepared.cleanup()

    def _out(name: str) -> Dict[str, Any]:
        r = results_by_name.get(name) or {}
        return r.get("output") if r.get("status") == "ok" and isinstance(r.get("output"), dict) else {}

    loud = _out("ffmpeg_loudness")
    sox = _out("sox_quality")
    vad = _out("silero_vad")
    praat = _out("parselmouth_acoustics")
    smile = _out("opensmile_egemaps")
    lib = _out("librosa_spectral")
    snd = _out("sound_analysis")
    hear = _out("nexus_hear")
    acc_e5 = _out("accent_english5")
    acc_yl = _out("accent_ylacombe")
    expr = _out("expression_superb")
    emb = _out("speaker_embedding")

    # Quality section (direct measurements)
    quality = {
        "kind": "measurement",
        "integrated_loudness_lufs": loud.get("integrated_loudness_lufs"),
        "loudness_range_lu": loud.get("loudness_range_lu"),
        "true_peak_dbfs": loud.get("true_peak_dbfs"),
        "rms_dbfs": sox.get("rms_dbfs"),
        "peak_dbfs": sox.get("peak_dbfs"),
        "crest_factor_db": sox.get("crest_factor_db"),
        "clipped_samples": sox.get("clipped_samples"),
        "clipping_detected": sox.get("clipping_detected"),
        "estimated_snr_db": sox.get("estimated_snr_db"),
        "silence_fraction": sox.get("silence_fraction"),
    }

    # Speech activity
    speech_duration_s = vad.get("speech_duration_s")
    speech_segments = {
        "kind": "classifier_estimate",
        "speech_duration_s": speech_duration_s,
        "speech_fraction": vad.get("speech_fraction"),
        "pause_fraction": vad.get("pause_fraction"),
        "segment_count": vad.get("segment_count"),
        "internal_pause_count": vad.get("internal_pause_count"),
        "mean_internal_pause_s": vad.get("mean_internal_pause_s"),
        "segments": vad.get("segments") or [],
    }

    # Transcript + speech rate
    word_count = hear.get("word_count")
    speech_rate_wpm = None
    if word_count and speech_duration_s and speech_duration_s > 0.25:
        speech_rate_wpm = round((word_count / speech_duration_s) * 60.0, 1)
    transcript = {
        "kind": "transcription",
        "text": hear.get("text"),
        "word_count": word_count,
        "speech_rate_wpm": speech_rate_wpm,
        "source": "nexus_hear (whisper-small)" if hear else None,
    }

    # Languages
    languages = {
        "kind": "classifier_estimate",
        "classifiers": (
            [{
                "adapter": "nexus_hear",
                "model": "openai/whisper-small",
                "detected_language": hear.get("language"),
                "speech_score": hear.get("speech_score"),
            }]
            if hear.get("language")
            else []
        ),
    }

    # Acoustics (direct measurements)
    snd_spec = snd.get("spectrum") or {}
    snd_ons = snd.get("onsets") or {}
    acoustics = {
        "kind": "measurement",
        "f0": praat.get("f0"),
        "formants": praat.get("formants"),
        "jitter_local_pct": praat.get("jitter_local_pct"),
        "shimmer_local_pct": praat.get("shimmer_local_pct"),
        "hnr_db": praat.get("hnr_db"),
        "spectral_centroid_hz": lib.get("spectral_centroid_hz") or snd_spec.get("spectral_centroid_hz"),
        "spectral_rolloff85_hz": lib.get("spectral_rolloff85_hz") or snd_spec.get("spectral_rolloff85_hz"),
        "spectral_bandwidth_hz": lib.get("spectral_bandwidth_hz") or snd_spec.get("spectral_bandwidth_hz"),
        "spectral_flatness": lib.get("spectral_flatness") or snd_spec.get("spectral_flatness"),
        "harmonic_to_percussive_ratio": (
            lib.get("harmonic_to_percussive_ratio")
            if lib.get("harmonic_to_percussive_ratio") is not None
            else snd_spec.get("harmonic_to_percussive_ratio")
        ),
        "onset_rate_per_sec": (
            lib.get("onset_rate_per_sec")
            if lib.get("onset_rate_per_sec") is not None
            else snd_ons.get("rate_per_sec")
        ),
        "egemaps_summary": smile.get("summary"),
    }

    # Accents (classifiers kept separate, never silently averaged)
    accent_classifiers = []
    for ad_name, acc in (("accent_ylacombe", acc_yl), ("accent_english5", acc_e5)):
        if acc:
            accent_classifiers.append({
                "adapter": ad_name,
                "model": acc.get("model_id"),
                "covers_scottish": acc.get("covers_scottish"),
                "top_predictions": acc.get("top_predictions"),
                "note": acc.get("note"),
            })
    accents = {
        "kind": "classifier_estimate",
        "classifiers": accent_classifiers,
    }

    # Expression (classifiers kept separate)
    expr_classifiers = []
    if expr:
        expr_classifiers.append({
            "adapter": "expression_superb",
            "model": expr.get("model_id"),
            "top_predictions": expr.get("top_predictions"),
            "note": expr.get("note"),
        })
    expression = {
        "kind": "classifier_estimate",
        "classifiers": expr_classifiers,
    }

    # Events (nonverbal & environmental from AST)
    all_sounds = hear.get("sounds") or []
    nonverbal = [s for s in all_sounds if (s.get("label") or "").lower() in NONVERBAL_HINTS]
    events = {
        "kind": "classifier_estimate",
        "source": "nexus_hear (MIT/ast-finetuned-audioset)" if hear else None,
        "all_sounds": all_sounds,
        "nonverbal_events": nonverbal,
    }

    # Speakers (diarization optional; single-speaker estimate if speech detected)
    speakers = {
        "kind": "estimate",
        "diarization_enabled": False,
        "estimated_speaker_count": 1 if (speech_duration_s and speech_duration_s >= 0.2) else 0,
        "embedding_available": bool(emb.get("dimensions")),
        "note": "No automatic identification of unknown humans.",
    }

    phonetics = {
        "kind": "unavailable",
        "status": "not_installed",
        "note": "Forced alignment / Allosaurus not yet enabled in this deployment.",
    }

    report: Dict[str, Any] = {
        "schema_version": SCHEMA_VERSION,
        "auris_version": __version__,
        "input_id": prepared.input_id,
        "captured_at": captured_at,
        "analysed_at": _now_iso(),
        "profile": profile,
        "audio_metadata": prepared.metadata,
        "quality": quality,
        "speech_segments": speech_segments,
        "speakers": speakers,
        "transcript": transcript,
        "acoustics": acoustics,
        "accents": accents,
        "languages": languages,
        "phonetics": phonetics,
        "expression": expression,
        "events": events,
        "sound": snd or None,
        "description": None,
        "adapter_results": adapter_results,
        "warnings": warnings,
    }
    report["description"] = _build_description(report)

    if include_embedding_vector and emb.get("vector"):
        report["_embedding_vector"] = emb["vector"]
    return report


def _cosine_similarity(vec_a: Sequence[float], vec_b: Sequence[float]) -> Optional[float]:
    if not vec_a or not vec_b or len(vec_a) != len(vec_b):
        return None
    dot = sum(a * b for a, b in zip(vec_a, vec_b))
    na = math.sqrt(sum(a * a for a in vec_a))
    nb = math.sqrt(sum(b * b for b in vec_b))
    if na <= 0 or nb <= 0:
        return None
    return round(dot / (na * nb), 4)


def _delta(a: Optional[float], b: Optional[float], ndigits: int = 2) -> Optional[float]:
    if a is None or b is None:
        return None
    return round(b - a, ndigits)


def compare_sounds(
    path_a: str | Path,
    path_b: str | Path,
) -> Dict[str, Any]:
    """Compare two general sound recordings: MFCC similarity, loudness, spectrum, onsets, hum, and sound events."""
    rep_a = analyse_audio(path_a, profile="sound")
    rep_b = analyse_audio(path_b, profile="sound")

    snd_a = rep_a.get("sound") or {}
    snd_b = rep_b.get("sound") or {}
    env_a = snd_a.get("loudness_envelope") or {}
    env_b = snd_b.get("loudness_envelope") or {}
    spec_a = snd_a.get("spectrum") or {}
    spec_b = snd_b.get("spectrum") or {}
    ons_a = snd_a.get("onsets") or {}
    ons_b = snd_b.get("onsets") or {}
    th_a = snd_a.get("tones_and_hum") or {}
    th_b = snd_b.get("tones_and_hum") or {}

    mfcc_a = [v for v in (spec_a.get("mfcc_means") or []) if v is not None]
    mfcc_b = [v for v in (spec_b.get("mfcc_means") or []) if v is not None]
    mfcc_sim = _cosine_similarity(mfcc_a, mfcc_b) if (len(mfcc_a) == len(mfcc_b) and mfcc_a) else None

    bands_a = spec_a.get("bands_pct") or {}
    bands_b = spec_b.get("bands_pct") or {}
    band_deltas = {
        k: _delta(bands_a.get(k), bands_b.get(k), 1)
        for k in sorted(set(bands_a.keys()) | set(bands_b.keys()))
    }

    ev_a = [e["label"] for e in ((rep_a.get("events") or {}).get("all_sounds") or [])[:5] if e.get("label")]
    ev_b = [e["label"] for e in ((rep_b.get("events") or {}).get("all_sounds") or [])[:5] if e.get("label")]
    set_a, set_b = set(ev_a), set(ev_b)

    deltas = {
        "mean_rms_dbfs_delta": _delta(env_a.get("mean_dbfs"), env_b.get("mean_dbfs"), 1),
        "max_rms_dbfs_delta": _delta(env_a.get("max_dbfs"), env_b.get("max_dbfs"), 1),
        "loudness_lufs_delta": _delta(
            (rep_a.get("quality") or {}).get("integrated_loudness_lufs"),
            (rep_b.get("quality") or {}).get("integrated_loudness_lufs"),
            1,
        ),
        "spectral_centroid_hz_delta": _delta(
            (spec_a.get("spectral_centroid_hz") or {}).get("median"),
            (spec_b.get("spectral_centroid_hz") or {}).get("median"),
            1,
        ),
        "onset_rate_per_sec_delta": _delta(ons_a.get("rate_per_sec"), ons_b.get("rate_per_sec"), 2),
        "dominant_pitch_hz_delta": _delta(th_a.get("dominant_pitch_hz"), th_b.get("dominant_pitch_hz"), 1),
        "band_pct_deltas_b_minus_a": band_deltas,
    }

    return {
        "schema_version": SCHEMA_VERSION,
        "analysed_at": _now_iso(),
        "profile": "sound",
        "mfcc_cosine_similarity": mfcc_sim,
        "similarity_note": "13-MFCC cosine similarity (-1 to 1; higher means closer overall acoustic timbre).",
        "sound_deltas_b_minus_a": deltas,
        "events_comparison": {
            "shared": [x for x in ev_a if x in set_b],
            "only_in_a": [x for x in ev_a if x not in set_b],
            "only_in_b": [x for x in ev_b if x not in set_a],
        },
        "hum_comparison": {
            "a": {"detected": th_a.get("hum_detected"), "hz": th_a.get("hum_hz")},
            "b": {"detected": th_b.get("hum_detected"), "hz": th_b.get("hum_hz")},
        },
        "sound_a": rep_a,
        "sound_b": rep_b,
    }


def compare_voices(
    path_a: str | Path,
    path_b: str | Path,
    *,
    profile: str = "full",
    synthetic_hint: bool = False,
) -> Dict[str, Any]:
    """Analyse two audio samples and compute acoustic deltas + voice embedding similarity."""
    if profile == "sound":
        return compare_sounds(path_a, path_b)
    rep_a = analyse_audio(path_a, profile=profile, synthetic_hint=synthetic_hint, include_embedding_vector=True)
    rep_b = analyse_audio(path_b, profile=profile, synthetic_hint=synthetic_hint, include_embedding_vector=True)

    vec_a = rep_a.pop("_embedding_vector", None)
    vec_b = rep_b.pop("_embedding_vector", None)
    sim = _cosine_similarity(vec_a, vec_b) if (vec_a and vec_b) else None

    f0_a = (rep_a.get("acoustics") or {}).get("f0") or {}
    f0_b = (rep_b.get("acoustics") or {}).get("f0") or {}
    form_a = (rep_a.get("acoustics") or {}).get("formants") or {}
    form_b = (rep_b.get("acoustics") or {}).get("formants") or {}

    deltas = {
        "median_f0_hz_delta": _delta(f0_a.get("median_hz"), f0_b.get("median_hz")),
        "speech_rate_wpm_delta": _delta(
            (rep_a.get("transcript") or {}).get("speech_rate_wpm"),
            (rep_b.get("transcript") or {}).get("speech_rate_wpm"),
            1,
        ),
        "loudness_lufs_delta": _delta(
            (rep_a.get("quality") or {}).get("integrated_loudness_lufs"),
            (rep_b.get("quality") or {}).get("integrated_loudness_lufs"),
        ),
        "hnr_db_delta": _delta(
            (rep_a.get("acoustics") or {}).get("hnr_db"),
            (rep_b.get("acoustics") or {}).get("hnr_db"),
        ),
        "f1_median_hz_delta": _delta(form_a.get("f1_median_hz"), form_b.get("f1_median_hz"), 1),
        "f2_median_hz_delta": _delta(form_a.get("f2_median_hz"), form_b.get("f2_median_hz"), 1),
        "spectral_centroid_hz_delta": _delta(
            ((rep_a.get("acoustics") or {}).get("spectral_centroid_hz") or {}).get("median"),
            ((rep_b.get("acoustics") or {}).get("spectral_centroid_hz") or {}).get("median"),
            1,
        ),
    }

    return {
        "schema_version": SCHEMA_VERSION,
        "analysed_at": _now_iso(),
        "profile": profile,
        "embedding_cosine_similarity": sim,
        "embedding_note": (
            "WavLM-base-plus-sv cosine similarity (-1 to 1; higher means acoustically closer voices). "
            "For authorized voice comparison only."
        ),
        "acoustic_deltas_b_minus_a": deltas,
        "voice_a": rep_a,
        "voice_b": rep_b,
    }


def list_nexus_voices(voice_url: str = NEXUS_VOICE_URL) -> Dict[str, Any]:
    with urllib.request.urlopen(f"{voice_url}/voices", timeout=10) as r:
        return json.loads(r.read().decode("utf-8"))


def _resolve_voice_names(requested: Optional[Sequence[str]], available: List[str]) -> List[str]:
    if not requested:
        return available
    resolved: List[str] = []
    for raw in requested:
        tok = raw.strip()
        if not tok:
            continue
        if tok.lower() == "all":
            return available
        if tok in available:
            name = tok
        elif tok.lower() in VOICE_ALIASES and VOICE_ALIASES[tok.lower()] in available:
            name = VOICE_ALIASES[tok.lower()]
        else:
            # Partial substring match
            matches = [v for v in available if tok.lower() in v.lower()]
            if len(matches) == 1:
                name = matches[0]
            else:
                raise ValueError(f"Unknown voice '{tok}'. Available: {', '.join(available)}")
        if name not in resolved:
            resolved.append(name)
    return resolved


def audition_voices(
    text: str,
    *,
    voices: Optional[Sequence[str]] = None,
    pitch_cents: int = 0,
    rate: float = 1.0,
    profile: str = "full",
    voice_url: str = NEXUS_VOICE_URL,
) -> Dict[str, Any]:
    """Synthesize identical text across candidate Piper voices via nexus_voice and compare them."""
    if not text or not text.strip():
        raise ValueError("Audition text must be non-empty")

    try:
        info = list_nexus_voices(voice_url)
    except (urllib.error.URLError, TimeoutError, OSError) as exc:
        raise RuntimeError(f"nexus_voice unreachable at {voice_url}: {exc}") from None

    available = info.get("voices") or []
    default_voice = info.get("default")
    chosen = _resolve_voice_names(voices, available)
    if not chosen:
        raise RuntimeError("No Piper voices available on nexus_voice")

    candidates: List[Dict[str, Any]] = []
    vectors: Dict[str, List[float]] = {}

    with tempfile.TemporaryDirectory(prefix="auris-audition-") as tmp:
        for voice_name in chosen:
            payload = json.dumps({
                "text": text,
                "voice": voice_name,
                "pitch_cents": int(pitch_cents),
                "rate": float(rate),
            }).encode("utf-8")
            req = urllib.request.Request(
                f"{voice_url}/say",
                data=payload,
                headers={"Content-Type": "application/json"},
                method="POST",
            )
            with urllib.request.urlopen(req, timeout=60) as resp:
                wav_bytes = resp.read()
                synth_ms = resp.headers.get("X-Synth-Ms")

            wav_path = Path(tmp) / f"{voice_name}.wav"
            wav_path.write_bytes(wav_bytes)
            rep = analyse_audio(
                wav_path,
                profile=profile,
                synthetic_hint=True,
                include_embedding_vector=True,
            )
            vec = rep.pop("_embedding_vector", None)
            if vec:
                vectors[voice_name] = vec
            candidates.append({
                "voice": voice_name,
                "is_default": voice_name == default_voice,
                "pitch_cents": int(pitch_cents),
                "rate": float(rate),
                "synth_ms": int(synth_ms) if synth_ms and synth_ms.isdigit() else None,
                "report": rep,
            })

    # Pairwise embedding similarities if embeddings were computed
    pairwise: Dict[str, Dict[str, Optional[float]]] = {}
    if len(vectors) >= 2:
        for va in vectors:
            pairwise[va] = {vb: _cosine_similarity(vectors[va], vectors[vb]) for vb in vectors if vb != va}

    return {
        "schema_version": SCHEMA_VERSION,
        "analysed_at": _now_iso(),
        "text": text,
        "pitch_cents": int(pitch_cents),
        "rate": float(rate),
        "profile": profile,
        "default_voice": default_voice,
        "candidate_count": len(candidates),
        "candidates": candidates,
        "pairwise_embedding_similarity": pairwise,
        "note": (
            "All candidates synthesized with identical text and settings via nexus_voice; "
            "temporary WAVs were deleted after analysis. Voice settings remain reversible."
        ),
    }


# ---------------------------------------------------------------------------
# Human-readable formatters
# ---------------------------------------------------------------------------

def format_text_report(report: Dict[str, Any]) -> str:
    meta = report.get("audio_metadata") or {}
    qual = report.get("quality") or {}
    vad = report.get("speech_segments") or {}
    tr = report.get("transcript") or {}
    ac = report.get("acoustics") or {}
    f0 = ac.get("f0") or {}
    form = ac.get("formants") or {}

    is_sound = report.get("profile") == "sound" and bool(report.get("sound"))
    lines = ["AURIS / Sound report" if is_sound else "AURIS / Voice report"]
    dur = meta.get("duration_s")
    dur_str = f"{dur:.2f} s" if dur is not None else "unknown"
    sr = meta.get("sample_rate_hz")
    lines.append(f"Input: {meta.get('filename', report.get('input_id'))} | duration: {dur_str} | sample rate: {sr or '?'} Hz")

    sp_s = vad.get("speech_duration_s")
    sp_est = (report.get("speakers") or {}).get("estimated_speaker_count", "?")
    lines.append(f"Speech: {f'{sp_s:.2f} s' if sp_s is not None else 'n/a'} | speakers: {sp_est} estimated")

    langs = (report.get("languages") or {}).get("classifiers") or []
    if langs:
        l0 = langs[0]
        sc = l0.get("speech_score")
        sc_txt = f" (speech score {sc:.2f})" if sc is not None else ""
        lines.append(f"Language: {l0.get('detected_language')}{sc_txt}")

    for clf in (report.get("accents") or {}).get("classifiers") or []:
        preds = clf.get("top_predictions") or []
        if preds:
            top_str = ", ".join(f"{p['label']} ({p['score']:.2f})" for p in preds[:4])
            lines.append(f"Accent [{clf['adapter']}]: {top_str}")

    if f0.get("median_hz") is not None:
        lines.append(f"Median fundamental frequency: {f0['median_hz']:.1f} Hz ({f0.get('valid_voiced_frames', 0)} voiced frames)")
    if f0.get("p5_hz") is not None and f0.get("p95_hz") is not None:
        lines.append(f"Pitch range (5th-95th percentile): {f0['p5_hz']:.1f}-{f0['p95_hz']:.1f} Hz")

    if tr.get("speech_rate_wpm") is not None:
        lines.append(f"Speech rate: {tr['speech_rate_wpm']:.0f} words/min")
    if vad.get("pause_fraction") is not None:
        lines.append(f"Pause fraction: {vad['pause_fraction'] * 100:.1f}%")

    if qual.get("integrated_loudness_lufs") is not None:
        lines.append(f"Loudness: {qual['integrated_loudness_lufs']:.1f} LUFS (peak {qual.get('true_peak_dbfs', 'n/a')} dBFS)")
    clip = qual.get("clipping_detected")
    if clip is not None:
        lines.append(f"Clipping: {'detected (' + str(qual.get('clipped_samples')) + ' samples)' if clip else 'none detected'}")

    f_parts = [f"F{i}={form.get(f'f{i}_median_hz'):.0f}Hz" for i in (1, 2, 3) if form.get(f"f{i}_median_hz") is not None]
    vq_parts = []
    if ac.get("jitter_local_pct") is not None:
        vq_parts.append(f"jitter={ac['jitter_local_pct']:.2f}%")
    if ac.get("shimmer_local_pct") is not None:
        vq_parts.append(f"shimmer={ac['shimmer_local_pct']:.2f}%")
    if ac.get("hnr_db") is not None:
        vq_parts.append(f"HNR={ac['hnr_db']:.1f}dB")
    if f_parts or vq_parts:
        lines.append(f"Voice quality / formants: {', '.join(f_parts + vq_parts)}")

    for clf in (report.get("expression") or {}).get("classifiers") or []:
        preds = clf.get("top_predictions") or []
        if preds:
            top_str = ", ".join(f"{p.get('display_label', p['label'])} ({p['score']:.2f})" for p in preds[:3])
            lines.append(f"Expression (model estimate): {top_str}")

    nonverbal = (report.get("events") or {}).get("nonverbal_events") or []
    if nonverbal:
        nv_str = ", ".join(f"{e['label']} ({e['score']:.2f})" for e in nonverbal[:4])
        lines.append(f"Nonverbal events: {nv_str}")
    else:
        lines.append("Nonverbal events: none above configured threshold")

    if tr.get("text"):
        lines.append(f"Transcript: \"{tr['text']}\"")

    if report.get("sound"):
        snd = report["sound"]
        env = snd.get("loudness_envelope") or {}
        ons = snd.get("onsets") or {}
        th = snd.get("tones_and_hum") or {}
        spec = snd.get("spectrum") or {}
        all_ev = (report.get("events") or {}).get("all_sounds") or []
        if all_ev:
            ev_str = ", ".join(f"{e['label']} ({e['score']:.2f})" for e in all_ev[:5])
            lines.append(f"Sound events: {ev_str}")
        if snd.get("character"):
            lines.append(f"Character: {', '.join(snd['character'])}")
        if env.get("mean_dbfs") is not None:
            lines.append(
                f"Loudness over time ({env.get('bin_s')}s bins): mean {env['mean_dbfs']} dBFS, "
                f"min {env.get('min_dbfs')} / max {env.get('max_dbfs')} dBFS (dynamic range {env.get('dynamic_range_db')} dB, "
                f"peak at {env.get('peak_t_s')}s, active {round((env.get('active_fraction') or 0)*100)}%)"
            )
        if ons.get("count") is not None:
            t_preview = ", ".join(f"{t}s" for t in (ons.get("times_s") or [])[:10])
            t_txt = f" [{t_preview}]" if t_preview else ""
            lines.append(
                f"Onsets: {ons['count']} ({ons.get('rate_per_sec')}/s, regularity={ons.get('regularity')}, "
                f"median IOI={ons.get('median_ioi_s')}s){t_txt}"
            )
        if th.get("hum_detected"):
            lines.append(f"Mains hum: detected at {th['hum_hz']} Hz (+{th.get('hum_prominence_db')} dB)")
        if th.get("dominant_pitch_hz") is not None:
            lines.append(f"Dominant pitch: {th['dominant_pitch_hz']} Hz")
        if th.get("dominant_peaks_hz"):
            pk_str = ", ".join(f"{p['hz']} Hz (+{p['prominence_db']} dB)" for p in th["dominant_peaks_hz"][:5])
            lines.append(f"Spectral peaks: {pk_str}")
        bands = spec.get("bands_pct") or {}
        if bands:
            b_str = ", ".join(f"{k}={v}%" for k, v in bands.items())
            lines.append(f"Spectrum bands: {b_str}")

    desc = (report.get("description") or {}).get("text")
    if desc:
        lines.append(f"Audio description: {desc}")

    for w in report.get("warnings") or []:
        lines.append(f"Warning: {w}")

    ar = report.get("adapter_results") or []
    ok_n = sum(1 for a in ar if a.get("status") == "ok")
    skip_n = sum(1 for a in ar if a.get("status") == "skipped")
    err_n = sum(1 for a in ar if a.get("status") not in ("ok", "skipped"))
    summary_parts = [f"{ok_n} succeeded"]
    if skip_n:
        summary_parts.append(f"{skip_n} skipped")
    if err_n:
        summary_parts.append(f"{err_n} failed")
    lines.append(f"Adapters: {', '.join(summary_parts)}")
    return "\n".join(lines)


def format_sound_compare_report(comp: Dict[str, Any]) -> str:
    a = comp["sound_a"]
    b = comp["sound_b"]
    d = comp["sound_deltas_b_minus_a"]
    ev = comp.get("events_comparison") or {}
    lines = [
        "AURIS / Sound comparison",
        f"Clip A: {(a.get('audio_metadata') or {}).get('filename')}  vs  Clip B: {(b.get('audio_metadata') or {}).get('filename')}",
        f"Timbre (MFCC) cosine similarity: {comp.get('mfcc_cosine_similarity') if comp.get('mfcc_cosine_similarity') is not None else 'n/a'}",
        "Sound deltas (B - A):",
        f"  Mean RMS: {d.get('mean_rms_dbfs_delta')} dB | Max RMS: {d.get('max_rms_dbfs_delta')} dB | LUFS: {d.get('loudness_lufs_delta')} | Centroid: {d.get('spectral_centroid_hz_delta')} Hz | Onset rate: {d.get('onset_rate_per_sec_delta')}/s",
        f"  Shared events: {', '.join(ev.get('shared') or []) or 'none'} | Only A: {', '.join(ev.get('only_in_a') or []) or 'none'} | Only B: {', '.join(ev.get('only_in_b') or []) or 'none'}",
        "",
        "--- Clip A ---",
        format_text_report(a),
        "",
        "--- Clip B ---",
        format_text_report(b),
    ]
    return "\n".join(lines)


def format_compare_report(comp: Dict[str, Any]) -> str:
    if comp.get("profile") == "sound":
        return format_sound_compare_report(comp)
    a = comp["voice_a"]
    b = comp["voice_b"]
    d = comp["acoustic_deltas_b_minus_a"]
    lines = [
        "AURIS / Voice comparison",
        f"Voice A: {(a.get('audio_metadata') or {}).get('filename')}  vs  Voice B: {(b.get('audio_metadata') or {}).get('filename')}",
        f"Embedding cosine similarity: {comp.get('embedding_cosine_similarity') if comp.get('embedding_cosine_similarity') is not None else 'n/a'}",
        "Acoustic deltas (B - A):",
        f"  Median F0: {d.get('median_f0_hz_delta')} Hz | Speech rate: {d.get('speech_rate_wpm_delta')} wpm | Loudness: {d.get('loudness_lufs_delta')} LUFS | HNR: {d.get('hnr_db_delta')} dB",
        f"  Formants: dF1={d.get('f1_median_hz_delta')} Hz, dF2={d.get('f2_median_hz_delta')} Hz | Spectral centroid: {d.get('spectral_centroid_hz_delta')} Hz",
        "",
        "--- Voice A ---",
        format_text_report(a),
        "",
        "--- Voice B ---",
        format_text_report(b),
    ]
    return "\n".join(lines)


def format_audition_report(aud: Dict[str, Any]) -> str:
    lines = [
        "AURIS / Voice audition",
        f"Text: \"{aud['text']}\"",
        f"Settings: pitch_cents={aud['pitch_cents']} | rate={aud['rate']} | profile={aud['profile']}",
        "",
        f"{'Voice':<36} {'F0 med':>8} {'F0 p5-p95':>13} {'WPM':>6} {'LUFS':>7} {'HNR':>7} {'Top accent':<22} {'Expression'}",
        "-" * 116,
    ]
    for c in aud.get("candidates") or []:
        rep = c["report"]
        f0 = (rep.get("acoustics") or {}).get("f0") or {}
        med = f"{f0['median_hz']:.0f}Hz" if f0.get("median_hz") is not None else "n/a"
        rng = f"{f0['p5_hz']:.0f}-{f0['p95_hz']:.0f}Hz" if (f0.get("p5_hz") and f0.get("p95_hz")) else "n/a"
        wpm_v = (rep.get("transcript") or {}).get("speech_rate_wpm")
        wpm = f"{wpm_v:.0f}" if wpm_v is not None else "n/a"
        lufs_v = (rep.get("quality") or {}).get("integrated_loudness_lufs")
        lufs = f"{lufs_v:.1f}" if lufs_v is not None else "n/a"
        hnr_v = (rep.get("acoustics") or {}).get("hnr_db")
        hnr = f"{hnr_v:.1f}dB" if hnr_v is not None else "n/a"

        acc_str = "n/a"
        aclf = (rep.get("accents") or {}).get("classifiers") or []
        if aclf and aclf[0].get("top_predictions"):
            p0 = aclf[0]["top_predictions"][0]
            acc_str = f"{p0['label']} ({p0['score']:.2f})"

        expr_str = "n/a"
        eclf = (rep.get("expression") or {}).get("classifiers") or []
        if eclf and eclf[0].get("top_predictions"):
            p0 = eclf[0]["top_predictions"][0]
            expr_str = f"{p0.get('display_label', p0['label'])} ({p0['score']:.2f})"

        tag = f"{c['voice']}*" if c.get("is_default") else c["voice"]
        lines.append(f"{tag:<36} {med:>8} {rng:>13} {wpm:>6} {lufs:>7} {hnr:>7} {acc_str:<22} {expr_str}")

    pw = aud.get("pairwise_embedding_similarity") or {}
    if pw:
        lines.append("")
        lines.append("Pairwise voice embedding cosine similarity:")
        for va, peers in pw.items():
            p_str = ", ".join(f"{vb}={sc}" for vb, sc in peers.items())
            lines.append(f"  {va}: {p_str}")

    lines.append("")
    lines.append("(* = current nexus_voice default. Scores are model outputs; TTS is out-of-distribution for accent/expression classifiers.)")
    return "\n".join(lines)
