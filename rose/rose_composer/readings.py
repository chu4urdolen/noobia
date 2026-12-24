"""Listeners' readings of a song, beside the machine's. Rose, 2026-12-24: "preserve a way for us to mark the beats ourselves as we listen [...]
And if we disagree about a passage, let us keep both readings for a while."

A reading is one file, `runs/RUN/readings/NAME-TIME.json`: never changed, never replaced; a second try is a second reading. It keeps the taps as
they came (`tapped_s`) and the correction for the listener's reaction beside them. Nothing here changes what the machine heard.
Only the standard library: the Nexus web page uses this too.
"""
from __future__ import annotations

import bisect
import csv
import json
import os
from pathlib import Path
import re
import statistics
import subprocess
import sys
import tempfile
import threading
import time

NOOBIA = Path(os.environ.get("NOOBIA", "/noobia"))
RUNS = Path(os.environ.get("ROSE_COMPOSER_RUNS", NOOBIA / "rose/rose_composer/runs"))
AUDIO_BYTES = 3_700_000         # the web gateway passes 4 MiB at once
encoding = threading.Lock()


def folder(run: str) -> Path:
    path = RUNS / run
    if not re.fullmatch(r"[a-z0-9][a-z0-9-]*", run) or not (path / "status.json").is_file():
        raise LookupError(f"no song called {run}")
    if json.loads((path / "status.json").read_text())["state"] != "done":
        raise LookupError(f"{run} is not finished")
    return path


def runs() -> list[dict]:
    out = []
    for status in sorted(RUNS.glob("*/status.json")):
        state = json.loads(status.read_text())
        if state["state"] == "done":
            mix = state["facts"]["tempo"]["mix"]
            out.append({"run": state["run"], "duration_s": state["facts"]["decode"]["duration_s"], "bpm": mix["bpm"], "trust": mix["trust"],
                        "readings": len(list(status.parent.glob("readings/*.json")))})
    return out


VERSIONS = {"played": "all.mid", "straight": "all-quantised.mid"}


def render(midi: Path, folder: Path) -> tuple[Path, list[str]]:
    """The notes on simple synthesised instruments, and the ffmpeg words that bring them to full level without bending anything."""
    wav = folder / "notes.wav"
    done = subprocess.run([sys.executable, str(Path(__file__).with_name("play_notes.py")), str(midi), str(wav)], capture_output=True, text=True, timeout=240)
    if done.returncode:
        raise RuntimeError("the notes could not be played: " + done.stderr.strip()[-200:])
    heard = subprocess.run(["ffmpeg", "-hide_banner", "-nostats", "-i", str(wav), "-af", "volumedetect", "-f", "null", "-"], capture_output=True, text=True, timeout=120)
    peak = re.search(r"max_volume: (-?[\d.]+) dB", heard.stderr)
    return wav, ["-af", f"volume={-1.5 - float(peak[1]):.1f}dB"] if peak else []


def audio(run: str, version: str = "") -> bytes:
    """The song for a browser, or its notes: as `played`, or `straight` (on the grid). Opus keeps the first sample in its place, so all three share
    the times of song.wav."""
    path = folder(run)
    midi = path / "midi" / VERSIONS[version] if version else None
    if midi and not midi.is_file():
        raise LookupError(f"{run} has no such notes")
    small = path / (f"listen-{version}.ogg" if version else "listen.ogg")
    with encoding, tempfile.TemporaryDirectory(dir=path) as work:
        if not small.exists() or midi and small.stat().st_mtime < midi.stat().st_mtime:
            seconds = json.loads((path / "status.json").read_text())["facts"]["decode"]["duration_s"]
            rate = int(min(128_000, max(24_000, AUDIO_BYTES * 8 / seconds * 0.93)))
            part = Path(work) / "part.ogg"
            wav, level = render(midi, Path(work)) if midi else (path / "song.wav", [])
            done = subprocess.run(["ffmpeg", "-v", "error", "-y", "-i", str(wav), *level, "-t", str(seconds), "-c:a", "libopus", "-vbr", "off", "-b:a", str(rate),
                                   str(part)], capture_output=True, text=True, timeout=240)
            if done.returncode:
                raise RuntimeError("ffmpeg: " + done.stderr.strip()[-200:])
            part.replace(small)
    return small.read_bytes()


# ---------------------------------------------------------------- how sure is a reading, and do two agree?

def uncertain(beats: list[float], duration: float) -> list[dict]:
    """Passages where these beats do not keep a pulse one could walk to: too often a gap is over a fifth away from the gaps around it."""
    if len(beats) < 9:
        return [{"from_s": 0.0, "to_s": round(duration, 2)}] if duration else []
    gaps = [b - a for a, b in zip(beats, beats[1:])]
    steady = []
    for i, gap in enumerate(gaps):
        near = statistics.median(gaps[max(0, min(i - 4, len(gaps) - 9)):][:9])
        steady.append(near / 1.2 <= gap <= near * 1.2)
    doubt = [sum(steady[max(0, i - 3):i + 4]) / len(steady[max(0, i - 3):i + 4]) < 0.8 for i in range(len(gaps))]
    out = []
    for i, d in enumerate(doubt):
        if d and out and out[-1]["to_s"] == round(beats[i], 2):
            out[-1]["to_s"] = round(beats[i + 1], 2)
        elif d:
            out.append({"from_s": round(beats[i], 2), "to_s": round(beats[i + 1], 2)})
    return out


def compare(mine: list[float], other: list[float], step: int = 8) -> list[dict]:
    """Passage by passage (eight of my beats): how many of my beats the other reading has too, and both tempos."""
    out = []
    for i in range(0, len(mine) - 1, step):
        part = mine[i:i + step + 1]
        gap = statistics.median(b - a for a, b in zip(part, part[1:]))
        near = min(0.12, 0.2 * gap)
        hits = 0
        for t in part[:step]:
            k = bisect.bisect_left(other, t)
            hits += any(abs(o - t) <= near for o in other[max(0, k - 1):k + 1])
        inside = [t for t in other if part[0] - near <= t <= part[-1] + near]
        theirs = 60 * (len(inside) - 1) / (inside[-1] - inside[0]) if len(inside) > 1 else None
        out.append({"from_s": round(part[0], 2), "to_s": round(part[-1], 2), "shared": round(hits / len(part[:step]), 2),
                    "bpm": round(60 / gap, 1), "other_bpm": round(theirs, 1) if theirs else None})
    return out


# ---------------------------------------------------------------- keeping them

def readings(run: str) -> list[dict]:
    machine = json.loads((folder(run) / "beats.json").read_text())["mix"]["beats_s"]
    out = []
    for path in sorted((folder(run) / "readings").glob("*.json"), key=lambda p: p.stat().st_mtime):
        r = json.loads(path.read_text())
        out.append(r | {"beside_the_machine": compare(r["beats_s"], machine)})
    return out


def add(run: str, data: dict) -> dict:
    path = folder(run)
    duration = json.loads((path / "status.json").read_text())["facts"]["decode"]["duration_s"]
    name = " ".join(str(data["name"]).split()) if isinstance(data, dict) and data.get("name") else ""
    if not name:
        raise ValueError("whose reading is it? The name is missing")
    taps = data.get("tapped_s")
    if not isinstance(taps, list) or len(taps) < 2 or not all(isinstance(t, (int, float)) and not isinstance(t, bool) and 0 <= t <= duration + 1 for t in taps):
        raise ValueError(f"tapped_s must be at least two times between 0 and {duration:.1f} seconds")
    late = data.get("late_ms", 0)
    if not isinstance(late, (int, float)) or not -500 <= late <= 500:
        raise ValueError("late_ms must be between -500 and 500")
    firsts = data.get("first_of_bar") or []
    if not isinstance(firsts, list) or not all(type(i) is int and 0 <= i < len(taps) for i in firsts):
        raise ValueError("first_of_bar must hold positions in tapped_s")
    order = sorted(range(len(taps)), key=lambda i: taps[i])
    beats = [round(max(0.0, taps[i] - late / 1000), 4) for i in order]
    reading = {"run": run, "name": name, "at": time.strftime("%Y-%m-%dT%H:%M:%S%z"), "comment": str(data.get("comment") or ""),
               "tapped_s": [round(taps[i], 4) for i in order], "late_ms": late, "beats_s": beats,
               "downbeats_s": [beats[n] for n, i in enumerate(order) if i in set(firsts)]}
    (path / "readings").mkdir(exist_ok=True)
    stem = (re.sub(r"[^a-z0-9]+", "-", name.lower()).strip("-") or "listener")[:60] + time.strftime("-%Y%m%d-%H%M%S")
    for n in range(1, 100):
        try:
            with open(path / "readings" / f"{stem}{'' if n == 1 else f'-{n}'}.json", "x") as out:
                json.dump(reading, out, ensure_ascii=False)
            break
        except FileExistsError:
            continue
    machine = json.loads((path / "beats.json").read_text())["mix"]["beats_s"]
    return reading | {"beside_the_machine": compare(beats, machine)}


def whole(run: str) -> dict:
    """All that the page draws."""
    path = folder(run)
    facts = json.loads((path / "status.json").read_text())["facts"]
    mix = json.loads((path / "beats.json").read_text())["mix"]
    notes = json.loads((path / "notes.json").read_text())
    with open(path / "loudness.csv") as rows:
        loud = [[float(r["centre_s"]), float(r["mix"]) if r["mix"] else None] for r in csv.DictReader(rows)][::2]
    credit = path / "credit.txt"            # who made the recording, and on which terms we may use it
    return {"run": run, "credit": credit.read_text().strip() if credit.exists() else "", "duration_s": facts["decode"]["duration_s"], "loudness": loud,
            "notes": {k: [[round(n["start_s"], 3), round(n["end_s"], 3), n["pitch"], n["velocity"]] for n in v] for k, v in notes.items() if v and k != "drums"},
            "machine": {"beats_s": mix["beats_s"], "downbeats_s": mix["downbeats_s"], "bpm": facts["tempo"]["mix"]["bpm"], "trust": facts["tempo"]["mix"]["trust"],
                        "metre": facts["sequences"]["metre"], "grid": facts["sequences"].get("grid"), "uncertain": uncertain(mix["beats_s"], facts["decode"]["duration_s"])},
            "readings": readings(run)}
