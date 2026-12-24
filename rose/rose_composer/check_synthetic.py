#!/usr/bin/env python3
"""Acceptance check with real models: a song made here, so the right answers are known. Takes about a minute.

    common/runtime/composer-venv/bin/python rose/rose_composer/check_synthetic.py
"""
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile

import numpy as np
import soundfile

RATE, BPM, BARS = 44100, 124, 20
BEAT = 60 / BPM
LEAD = 0.75         # seconds of silence before the first beat


def song(folder: Path):
    rng = np.random.default_rng(4)
    total = int((LEAD + BARS * 4 * BEAT + 1.5) * RATE)
    parts = {k: np.zeros(total) for k in ("drums", "bass", "keys")}
    truth = {"kick": [], "snare": [], "hihat": [], "bass": []}

    def put(part, when, sound):
        i = int(when * RATE)
        parts[part][i:i + len(sound)] += sound[:total - i]
    t = np.arange(int(0.3 * RATE)) / RATE
    kick = np.sin(2 * np.pi * (45 * t + 60 * 0.03 * (1 - np.exp(-t / 0.03)))) * np.exp(-t / 0.09)
    snare = (0.6 * rng.standard_normal(len(t)) * np.exp(-t / 0.05) + 0.5 * np.sin(2 * np.pi * 190 * t) * np.exp(-t / 0.06))
    n = rng.standard_normal(len(t)) * np.exp(-t / 0.018)
    hat = np.diff(np.diff(n, prepend=0), prepend=0) * 0.25

    def tone(pitch, length, partials, decay):
        x = np.arange(int(length * RATE)) / RATE
        f = 440 * 2 ** ((pitch - 69) / 12)
        y = sum(a * np.sin(2 * np.pi * f * (k + 1) * x) for k, a in enumerate(partials)) * np.exp(-x / decay)
        fade = min(len(x) // 2, 400)
        y[:fade] *= np.linspace(0, 1, fade)
        y[-fade:] *= np.linspace(1, 0, fade)
        return y
    roots = [33, 29, 36, 31]            # A1 F1 C2 G1
    for bar in range(BARS):
        for b in range(4):
            at = LEAD + (bar * 4 + b) * BEAT
            if b in (0, 2):
                put("drums", at, 0.8 * kick); truth["kick"].append(at)
            else:
                put("drums", at, 0.45 * snare); truth["snare"].append(at)
            for h in (0, 0.5):
                put("drums", at + h * BEAT, 0.35 * hat); truth["hihat"].append(at + h * BEAT)
            put("bass", at, 0.3 * tone(roots[bar % 4], BEAT * 0.9, [1, .6, .35, .2, .1], 0.6)); truth["bass"].append((at, roots[bar % 4]))
        for p in (12, 16 if roots[bar % 4] in (29, 36, 31) else 15, 19):
            put("keys", LEAD + bar * 4 * BEAT, 0.1 * tone(roots[bar % 4] + 12 + p, 4 * BEAT * 0.95, [1, .5, .25, .15], 1.8))
    mix = sum(parts.values())
    soundfile.write(folder / "synthetic.wav", np.stack([mix, mix], 1) * 0.7 / np.abs(mix).max(), RATE)
    return truth


def score(found, wanted, window=0.05):
    found, wanted = np.asarray(found, float), np.asarray(wanted, float)
    if not len(found):
        return 0.0, 0.0
    d = np.abs(found[:, None] - wanted[None, :]) <= window
    return round(float(d.any(1).mean()), 2), round(float(d.any(0).mean()), 2)       # right among those found, found among those there


with tempfile.TemporaryDirectory(dir=os.environ.get("CHECK_TMP")) as folder:
    folder = Path(folder)
    truth = song(folder)
    done = subprocess.run([str(Path(__file__).with_name("compose.py")), "run", str(folder / "synthetic.wav"), "--stems", "4"],
                          env=os.environ | {"ROSE_COMPOSER_RUNS": str(folder / "runs")}, stdout=subprocess.PIPE, text=True)
    result = json.loads(done.stdout)
    if not result["ok"]:
        sys.exit(done.stdout)
    run = Path(result["folder"])
    facts = json.loads((run / "status.json").read_text())["facts"]
    notes = json.loads((run / "notes.json").read_text())
    parts = [s for s in json.loads((run / "sequences.json").read_text())["sequences"] if s["kind"] == "sequence"]
    print(subprocess.run([str(Path(__file__).with_name("compose.py")), "show", run.name], capture_output=True, text=True,
                         env=os.environ | {"ROSE_COMPOSER_RUNS": str(folder / "runs")}).stdout)
    bass = [(n["start_s"], n["pitch"]) for n in notes["bass"]]
    right = [any(abs(s - t) <= 0.06 and p == q for s, p in bass) for t, q in truth["bass"]]
    starts = [LEAD + 4 * BEAT * b for b in range(BARS)]
    late = [min(abs(s["start_s"] - x) for x in starts) for s in parts]
    checks = {"tempo of the song": abs(facts["tempo"]["mix"]["bpm"] - BPM) < 0.6,
              f"sequences begin on the bar ({len(parts)} of {BARS}, worst {max(late) * 1000:.0f} ms)": len(parts) >= BARS - 1 and max(late) < 0.06,
              f"bass notes right ({np.mean(right):.0%})": np.mean(right) >= 0.8}
    for name in ("kick", "snare", "hihat"):
        p, r = score([n["start_s"] for n in notes["drums"] if n["name"] == name], truth[name])
        checks[f"{name}: {p:.0%} of those found are right, {r:.0%} of those there are found"] = p >= 0.8 and r >= 0.8
    for name, good in checks.items():
        print("ok  " if good else "FAIL", name)
    print("seconds:", result["seconds"])
    sys.exit(0 if all(checks.values()) else 1)
