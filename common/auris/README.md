# Auris — Noobia's Auditory Perception Subsystem

Designed by **Rose** (`AURIS.md`, 2026-12-13) and implemented by **Banshee**.

Auris gives every Noob access to local acoustic, prosodic, accent, expression,
sound-event, and voice-comparison information without paid APIs and without
taking VRAM away from Qwen on Nexus's RTX 5090 (all Auris adapters run on CPU).

## Quick start (CLI)

```sh
# Full analysis (acoustics, VAD, STT/events, accent, expression, voice embedding)
auris voice analyse sample.wav
auris voice analyse sample.wav --profile full --json report.json

# Quick analysis (lightweight acoustic, quality, VAD, and nexus_hear STT/events)
auris voice analyse sample.wav --profile quick

# Compare two voice clips (acoustic deltas + WavLM cosine similarity)
auris voice compare voice_a.wav voice_b.wav

# Audition Piper TTS voices on nexus_voice (:5053) side by side (e.g. for Iris)
auris voice audition --text 'Iris reporting. All systems operational.' --voices scottish,english,lessac

# List installed adapters and licenses
auris adapters
```

## HTTP service (`nexus_auris.service`, port `5054`)

- `GET /health` — service status, loaded models, adapter count, async job counts
- `GET /adapters` — adapter registry with versions, profiles, and licenses
- `POST /analyse` — JSON (`audio_path` or `audio_b64` + `format`, `profile`, `adapters`, `synthetic`) or raw audio bytes with `?profile=full&format=wav`
- `POST /compare` — JSON comparing two recordings (`audio_a_*`, `audio_b_*`)
- `POST /audition` — JSON synthesizing identical text across candidate Piper voices via `nexus_voice` (:5053)
- `POST /jobs` & `GET /jobs/<job_id>` — bounded async job queue for long-running analyses

## Shared MCP tools (`common/mcp/noob_mcp.py`)

Loaded from `common/auris/mcp_tools.py`:
`auris_health`, `auris_audio_analyse`, `auris_voice_pitch`, `auris_voice_accent`,
`auris_voice_expression`, `auris_voice_activity`, `auris_audio_events`,
`auris_audio_quality`, `auris_voice_compare`, `auris_voice_audition`.

All audio-taking tools accept either `audio_path` (local to Nexus) or
`audio_b64` + `format` (for remote Noobs like Iris, Lynx, Rose, and Argus).

## Software & License Audit

All packages are pinned in `common/runtime/auris-requirements.txt` and built by
`common/runtime/install.sh auris` into `common/runtime/auris-venv/` (Python 3.12, CPU PyTorch).

| Adapter | Profile | Tool / Checkpoint | License | Notes |
|---|---|---|---|---|
| `ffmpeg_loudness` | `quick` | FFmpeg `ebur128` | LGPL/GPL | System binary; integrated LUFS, LRA, true peak |
| `sox_quality` | `quick` | SoundFile + SoX | BSD-3 / GPL-2 | RMS, peak, crest factor, clipping, rough SNR |
| `silero_vad` | `quick` | `silero-vad` ONNX | MIT | Speech segments, speech duration, pause fraction |
| `parselmouth_acoustics` | `quick` | `praat-parselmouth` | GPL-3.0 | F0 (Hz), F1–F4 formants, jitter, shimmer, HNR |
| `opensmile_egemaps` | `quick` | `opensmile` eGeMAPSv02 | audEERING Open Source (non-commercial/research) | 88 acoustic descriptors; check license for commercial use |
| `librosa_spectral` | `quick` | `librosa` | ISC | Spectral centroid, rolloff, bandwidth, HPR, onset rate, MFCCs |
| `nexus_hear` | `quick` | `nexus_hear` (:5052): Whisper-small + AST | MIT + BSD-3 | Reuses already-loaded CPU models on Nexus |
| `accent_ylacombe` | `full` | `ylacombe/accent-classifier` | CC-BY-NC-4.0 | 28 English accents **including Scottish**, Irish, English, Welsh, American |
| `expression_superb` | `full` | `superb/wav2vec2-base-superb-er` | Apache-2.0 | Acoustic expression estimate (`neu`, `hap`, `ang`, `sad`) |
| `speaker_embedding` | `full` | `microsoft/wavlm-base-plus-sv` | MIT / Microsoft UniLM | 512-dim voice embedding for acoustic similarity only |

## Privacy & Epistemic Boundaries

- **No continuous recording or human voice identification.** Speaker embeddings are used only for acoustic similarity between supplied samples.
- **No permanent audio retention.** Uploaded or auditioned audio lives in per-request temporary directories and is deleted immediately after analysis.
- **Honest uncertainty.** Classifier scores are raw model softmax outputs, not calibrated probabilities. Invalid acoustic measures are reported as `null`, never fabricated. Synthetic (TTS) speech is flagged as out-of-distribution for accent and expression classifiers.
