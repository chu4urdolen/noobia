#!/usr/bin/env python3
"""rose-composer: a song goes in; tracks, loudness, notes, tempo and sequences of four beats come out.

    rose-composer start SONG [--stems 4|6] [--name NAME]   begin in the background; answers at once with a run ID
    rose-composer status [RUN]                             what it is doing (without RUN: all runs)
    rose-composer show RUN [--sequence S012]               the result in brief, or one sequence with everything in it
    rose-composer run SONG ...                             the same as start, but stays until it is done

Everything runs on Nexus, on the CPU; no song leaves the house. Results are in rose/rose_composer/runs/RUN (not in Git). README.md says
what each file holds and how far to trust it. Nothing here switches any device: each sequence has an empty `actions` list for that day.
"""
from __future__ import annotations

import argparse
import fcntl
import hashlib
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import time

HERE = Path(__file__).resolve().parent
NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
RUNS = Path(os.environ.get("ROSE_COMPOSER_RUNS", HERE / "runs"))
RUNTIME = NOOBIA / "common/runtime"
PYTHON = RUNTIME / "composer-venv/bin/python"
RATE = 44100
MODELS = {4: "htdemucs", 6: "htdemucs_6s"}
PITCH_RANGE = {"bass": (30, 500), "vocals": (65, 1500)}         # Hz; nothing outside is that instrument's own note
DRUMS = {"kick": 36, "snare": 38, "hihat": 42}                  # General MIDI, channel 10
BANDS = {"kick": (30, 130), "snare": (1000, 5000), "hihat": (7000, 16000)}      # Hz


def fail(text: str) -> None:
    print(json.dumps({"ok": False, "error": text}, ensure_ascii=False))
    raise SystemExit(1)


def save(path: Path, value) -> None:
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(value, indent=1, ensure_ascii=False) + "\n")
    temporary.replace(path)


def load(path: Path, default=None):
    return json.loads(path.read_text()) if path.exists() else default


def digest(path: Path) -> str:
    with path.open("rb") as handle:
        return hashlib.file_digest(handle, "sha256").hexdigest()


# ---------------------------------------------------------------- the stages; each writes files and is not repeated once done

def decode(song: Path, run: Path) -> dict:
    """The one clock: every time in every result counts from the first sample of this song.wav."""
    result = subprocess.run(["ffmpeg", "-nostdin", "-v", "error", "-y", "-i", str(song), "-map", "0:a:0", "-ac", "2", "-ar", str(RATE),
                             "-c:a", "pcm_f32le", str(run / "song.wav")], capture_output=True, text=True, timeout=600)
    if result.returncode:
        raise RuntimeError("ffmpeg could not read the song: " + (result.stderr.strip().splitlines() or ["no reason given"])[-1])
    import soundfile
    info = soundfile.info(run / "song.wav")
    if info.duration < 2:
        raise RuntimeError("the song is shorter than two seconds")
    return {"duration_s": round(info.duration, 4), "sample_rate": RATE}


def separate(run: Path, stems: int) -> dict:
    import soundfile
    import torch
    from demucs.api import Separator
    separator = Separator(MODELS[stems], device="cpu")
    audio, _ = soundfile.read(run / "song.wav", dtype="float32", always_2d=True)
    mix, parts = separator.separate_tensor(torch.from_numpy(audio.T.copy()), RATE)
    (run / "stems").mkdir(exist_ok=True)
    for name, part in parts.items():        # float WAV: nothing is clipped, rescaled or normalised
        soundfile.write(run / "stems" / f"{name}.wav", part.numpy().T, RATE, subtype="FLOAT")
    left = float((sum(parts.values()) - mix).pow(2).mean().sqrt() / mix.pow(2).mean().sqrt().clamp(min=1e-9))
    return {"model": MODELS[stems], "tracks": sorted(parts), "left_over": round(left, 4)}


def tracks(run: Path) -> dict[str, Path]:
    return {"mix": run / "song.wav", **{p.stem: p for p in sorted((run / "stems").glob("*.wav"))}}


def loudness(run: Path) -> dict:
    """Integrated LUFS (ITU-R BS.1770, gated), peak, and a curve: momentary loudness (400 ms) every 100 ms."""
    import numpy as np
    import pyloudnorm
    import soundfile
    meter = pyloudnorm.Meter(RATE)
    out, curves = {}, {}
    for name, path in tracks(run).items():
        audio, _ = soundfile.read(path, dtype="float64", always_2d=True)
        with np.errstate(divide="ignore"):
            whole = float(meter.integrated_loudness(audio))
        weighted = audio
        for stage in meter._filters.values():
            weighted = stage.apply_filter(weighted.copy())
        energy = np.concatenate([[0.0], np.cumsum((weighted ** 2).sum(axis=1))])
        block, hop = int(0.4 * RATE), int(0.1 * RATE)
        ends = np.arange(block, len(energy), hop)
        curve = -0.691 + 10 * np.log10(np.maximum((energy[ends] - energy[ends - block]) / block, 1e-12))
        curves[name] = np.round(np.maximum(curve, -120), 1)
        peak = float(np.abs(audio).max())
        out[name] = {"lufs": round(whole, 2) if np.isfinite(whole) else None, "peak_dbfs": round(20 * np.log10(max(peak, 1e-6)), 2),
                     "loudest_moment_lufs": round(float(curve.max()), 1) if len(curve) else None}
    base = out["mix"]["lufs"]
    for name, row in out.items():       # a separator always returns every track, also an instrument that never plays
        row["faint"] = base is not None and (row["lufs"] is None or row["lufs"] < base - 25)
        row["silent"] = row["lufs"] is None or (base is not None and row["lufs"] < base - 40)     # no notes, no tempo: they would be ghosts
    rows = min(len(c) for c in curves.values())
    lines = ["centre_s," + ",".join(curves)] + [f"{0.2 + 0.1 * i:.1f}," + ",".join(str(c[i]) for c in curves.values()) for i in range(rows)]
    (run / "loudness.csv").write_text("\n".join(lines) + "\n")
    return out


def beats(run: Path, silent: set[str]) -> dict:
    import soundfile
    from beat_this.inference import Audio2Beats
    from sequences import compare, tempo
    tracker = Audio2Beats(checkpoint_path="final0", device="cpu")
    out, times = {}, {}
    for name, path in tracks(run).items():
        if name in silent:
            times[name] = {"beats_s": [], "downbeats_s": []}
            out[name] = {"bpm": None, "beats": 0, "steady": None, "coverage": None, "trust": "none", "why": "the track is silent"}
            continue
        audio, _ = soundfile.read(path, dtype="float32", always_2d=True)
        found, down = tracker(audio.mean(axis=1), RATE)
        times[name] = {"beats_s": [round(float(t), 4) for t in found], "downbeats_s": [round(float(t), 4) for t in down]}
        out[name] = tempo(times[name]["beats_s"], len(audio) / RATE)
    for name in out:
        if name != "mix":
            out[name].update(compare(out[name], times[name]["beats_s"], out["mix"], times["mix"]["beats_s"]))
    save(run / "beats.json", times)
    return out


def drum_hits(audio, rate: int) -> list[dict]:
    """Kick, snare and hi-hat by where in the spectrum energy suddenly appears. Rough: toms, claps and cymbals land on the nearest."""
    import librosa
    import numpy as np
    hop = 256
    spectrum = np.abs(librosa.stft(audio, n_fft=1024, hop_length=hop))
    pitch = librosa.fft_frequencies(sr=rate, n_fft=1024)
    hits = []
    if spectrum.max() < 1e-3:
        return hits
    for name, (low, high) in BANDS.items():
        band = spectrum[(pitch >= low) & (pitch < high)]        # not logarithmic: a snare's little bass must stay little
        rise = np.maximum(0, np.diff(band, axis=1, prepend=band[:, :1])).mean(axis=0)
        top = np.percentile(rise, 99.5)
        if top <= 1e-3:
            continue
        strength = rise / top
        frames = librosa.util.peak_pick(strength, pre_max=6, post_max=6, pre_avg=20, post_avg=20, delta=0.18, wait=10)
        for f in frames:
            t = float(f * hop / rate)
            hits.append({"start_s": round(t, 4), "end_s": round(t + 0.08, 4), "pitch": DRUMS[name], "name": name,
                         "velocity": int(np.clip(30 + 97 * min(1.0, strength[f]), 1, 127))})
    return sorted(hits, key=lambda h: (h["start_s"], h["pitch"]))


def midi(run: Path, bpm: float | None, silent: set[str]) -> dict:
    import pretty_midi
    import soundfile
    from basic_pitch import ICASSP_2022_MODEL_PATH
    from basic_pitch.inference import Model, predict
    from sequences import note_name
    model = Model(ICASSP_2022_MODEL_PATH)
    (run / "midi").mkdir(exist_ok=True)
    counts, notes = {}, {}
    together = pretty_midi.PrettyMIDI(initial_tempo=bpm or 120)
    programs = {"vocals": 52, "bass": 33, "guitar": 27, "piano": 0, "other": 48}
    for name, path in tracks(run).items():
        if name == "mix":
            continue
        if name in silent:
            notes[name] = []
        elif name == "drums":
            audio, _ = soundfile.read(path, dtype="float32", always_2d=True)
            notes[name] = drum_hits(audio.mean(axis=1), RATE)
        else:
            low, high = PITCH_RANGE.get(name, (None, None))
            _, _, events = predict(path, model, minimum_frequency=low, maximum_frequency=high)
            notes[name] = sorted(({"start_s": round(float(s), 4), "end_s": round(float(e), 4), "pitch": int(p), "name": note_name(int(p)),
                                   "velocity": max(1, min(127, round(float(a) * 127)))} for s, e, p, a, _ in events),
                                 key=lambda n: (n["start_s"], n["pitch"]))
        single = pretty_midi.PrettyMIDI(initial_tempo=bpm or 120)
        for file in (single, together):
            part = pretty_midi.Instrument(program=programs.get(name, 0), is_drum=name == "drums", name=name)
            part.notes = [pretty_midi.Note(n["velocity"], n["pitch"], n["start_s"], n["end_s"]) for n in notes[name]]
            file.instruments.append(part)
        single.write(str(run / "midi" / f"{name}.mid"))
        counts[name] = {"notes": len(notes[name]), "how": "silent track, not listened to" if name in silent else "drum hits by frequency band (rough)" if name == "drums" else "Basic Pitch"}
    together.write(str(run / "midi" / "all.mid"))
    save(run / "notes.json", notes)
    return counts


def sequences(run: Path, facts: dict) -> dict:
    import numpy as np
    import soundfile
    from sequences import cut, notes_in
    times, notes = load(run / "beats.json"), load(run / "notes.json")
    rows, heard = cut(times["mix"]["beats_s"], times["mix"]["downbeats_s"], facts["decode"]["duration_s"])
    for row in rows:
        row["tracks"] = {}
        row["actions"] = []         # for later: what a light, a screen or a robot does here. Nothing reads it yet.
    for name, path in tracks(run).items():
        audio, _ = soundfile.read(path, dtype="float64", always_2d=True)
        energy = np.concatenate([[0.0], np.cumsum((audio ** 2).mean(axis=1))])

        def level(a, b):
            i, j = (min(len(energy) - 1, int(round(t * RATE))) for t in (a, b))
            return round(max(-120.0, 10 * float(np.log10(max((energy[j] - energy[i]) / max(1, j - i), 1e-12)))), 1)
        for row in rows:
            edges = row["beats_s"] + [row["end_s"]]
            row["tracks"][name] = {"rms_dbfs": level(row["start_s"], row["end_s"]), "rms_dbfs_per_beat": [level(a, b) for a, b in zip(edges, edges[1:])]}
            if name in notes:
                row["tracks"][name]["notes"] = notes_in(row, notes[name])
    save(run / "sequences.json", {"schema": 1, "beats_per_sequence": 4, "placed_by_downbeats": heard, "sequences": rows})
    whole = [r for r in rows if r["kind"] == "sequence"]
    return {"sequences": len(whole), "other_parts": len(rows) - len(whole), "placed_by_downbeats": heard,
            "on_downbeat": sum(r["on_downbeat"] for r in whole)}


def process(run: Path) -> dict:
    """Do whatever is not done yet. A run that was interrupted continues where it stopped."""
    sys.path.insert(0, str(HERE))
    state = load(run / "status.json")
    facts = state["facts"]
    def silent():
        return {name for name, row in facts["loudness"].items() if row["silent"]}
    stages = [("decode", lambda: decode(Path(state["song"]), run)), ("separate", lambda: separate(run, state["stems"])),
              ("loudness", lambda: loudness(run)), ("tempo", lambda: beats(run, silent())), ("midi", lambda: midi(run, facts["tempo"]["mix"]["bpm"], silent())),
              ("sequences", lambda: sequences(run, facts))]
    RUNS.mkdir(parents=True, exist_ok=True)
    state.update(state="waiting for another song", error=None)
    save(run / "status.json", state)
    with open(RUNS / ".lock", "w") as one_at_a_time:
        fcntl.flock(one_at_a_time, fcntl.LOCK_EX)
        try:
            for name, work in stages:
                if name in facts:
                    continue
                state.update(state="running", stage=name, pid=os.getpid())
                save(run / "status.json", state)
                began = time.monotonic()
                facts[name] = work()
                state["seconds"][name] = round(time.monotonic() - began, 1)
            state.update(state="done", stage=None)
        except Exception as exc:
            state.update(state="failed", error=f"{type(exc).__name__}: {exc}")
        state["pid"] = None
        save(run / "status.json", state)
    return state


# ---------------------------------------------------------------- the commands

def prepare(args) -> Path:
    song = Path(args.song).expanduser().resolve()
    if not song.is_file():
        fail(f"no such file: {song}")
    if not PYTHON.exists():
        fail(f"the composer's runtime is missing; build it with {RUNTIME}/install.sh composer")
    name = re.sub(r"[^a-z0-9]+", "-", (args.name or song.stem).lower()).strip("-") or "song"
    sha = digest(song)
    run = RUNS / f"{name}-{sha[:6]}-{args.stems}"
    if not (run / "status.json").exists():
        run.mkdir(parents=True, exist_ok=True)
        save(run / "status.json", {"run": run.name, "state": "new", "song": str(song), "sha256": sha, "stems": args.stems, "stage": None,
                                   "started": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "seconds": {}, "facts": {}, "error": None, "pid": None})
    return run


def find(name: str) -> Path:
    run = RUNS / name
    if Path(name).name != name or not (run / "status.json").exists():
        fail(f"no run called {name}; `rose-composer status` lists them")
    return run


def brief(run: Path) -> dict:
    state = load(run / "status.json")
    if state["pid"] and not Path(f"/proc/{state['pid']}").exists():
        state.update(state="interrupted", error="its process is gone; `rose-composer start` with the same song continues it")
    return {k: state[k] for k in ("run", "state", "stage", "error", "seconds")} | {"folder": str(run)}


def show(run: Path, sequence: str | None) -> None:
    state = load(run / "status.json")
    if state["state"] != "done":
        fail(f"{run.name} is {brief(run)['state']}, not done")
    whole = load(run / "sequences.json")
    if sequence:
        row = next((r for r in whole["sequences"] if r["id"].lower() == sequence.lower()), None)
        if not row:
            fail(f"no sequence {sequence}; they run from S001 to {whole['sequences'][-1]['id']}")
        print(json.dumps(row, indent=1, ensure_ascii=False))
        return
    f = state["facts"]
    lines = [f"{run.name}: {f['decode']['duration_s']:.1f} s, separated with {f['separate']['model']}", "",
             f"{'track':8} {'LUFS':>7} {'peak dB':>8} {'BPM':>7} {'trust':>7}  {'against the song':18} {'notes':>6}"]
    for name, level in f["loudness"].items():
        t = f["tempo"][name]
        against = "" if name == "mix" else f"{t.get('relation')}" + (f" ({t['beats_shared']:.0%})" if t.get("beats_shared") is not None else "")
        lines.append(f"{name:8} {level['lufs'] if level['lufs'] is not None else 'silent':>7} {level['peak_dbfs']:>8} {t['bpm'] or '-':>7} {t['trust']:>7}  "
                     f"{against:18} {f['midi'].get(name, {}).get('notes', ''):>6}" + ("  silent" if level["silent"] else "  faint: perhaps only leakage" if level["faint"] else ""))
    s = f["sequences"]
    lines += ["", f"{s['sequences']} sequences of 4 beats, {s['on_downbeat']} of them begin on a heard first beat of a bar; {s['other_parts']} other parts "
              "(lead-in, short, tail).", f"Everything: {run}"]
    print("\n".join(lines))


def main() -> int:
    parser = argparse.ArgumentParser(prog="rose-composer", description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    commands = parser.add_subparsers(dest="command", required=True)
    for command in ("start", "run"):
        p = commands.add_parser(command)
        p.add_argument("song")
        p.add_argument("--stems", type=int, choices=sorted(MODELS), default=6,
                       help="6 (default): vocals, drums, bass, guitar, piano, other; 4: without guitar and piano, which are the weaker ones")
        p.add_argument("--name", help="a name for the run (default: the file's name)")
    commands.add_parser("status").add_argument("run", nargs="?")
    p = commands.add_parser("show")
    p.add_argument("run")
    p.add_argument("--sequence")
    commands.add_parser("_work").add_argument("run")
    args = parser.parse_args()
    environment = {"HF_HOME": str(RUNTIME / "models/hf"), "TORCH_HOME": str(RUNTIME / "models/torch"), "HF_HUB_OFFLINE": "1"}

    if args.command == "_work":
        return 0 if process(find(args.run))["state"] == "done" else 1
    if args.command == "status":
        found = [find(args.run)] if args.run else sorted(p.parent for p in RUNS.glob("*/status.json"))
        print(json.dumps({"ok": True, "runs": [brief(r) for r in found]}, indent=1, ensure_ascii=False))
        return 0
    if args.command == "show":
        show(find(args.run), args.sequence)
        return 0
    run = prepare(args)
    work = [str(PYTHON), str(HERE / "compose.py"), "_work", run.name]
    if args.command == "run":
        subprocess.run(["nice", "-n", "10", *work], env=os.environ | environment, stdout=sys.stderr, check=False)
        result = brief(run)
        print(json.dumps({"ok": result["state"] == "done", **result}, indent=1, ensure_ascii=False))
        return 0 if result["state"] == "done" else 1
    if brief(run)["state"] in ("running", "waiting for another song", "done"):
        print(json.dumps({"ok": True, "note": "this song is already here", **brief(run)}, indent=1, ensure_ascii=False))
        return 0
    settings = [f"--setenv={k}={v}" for k, v in (environment | {"NOOBIA": str(NOOBIA), "ROSE_COMPOSER_RUNS": str(RUNS)}).items()]
    started = subprocess.run(["systemd-run", "--user", "--collect", "--quiet", f"--unit=rose-composer-{run.name}", "--property=Nice=10",
                              "--property=RuntimeMaxSec=7200", *settings, *work], capture_output=True, text=True, timeout=20)
    if started.returncode:
        fail("could not start in the background: " + started.stderr.strip())
    print(json.dumps({"ok": True, "run": run.name, "state": "started", "next": f"rose-composer status {run.name}"}, indent=1))
    return 0


if __name__ == "__main__":
    sys.exit(main())
