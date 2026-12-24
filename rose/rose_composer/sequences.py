"""The composer's arithmetic: tempo, and the song cut into sequences of four beats. Only numpy, so it is easy to test and to read."""
from __future__ import annotations

import numpy as np

BEATS = 4
NOTE_NAMES = ["C", "C#", "D", "D#", "E", "F", "F#", "G", "G#", "A", "A#", "B"]


def note_name(pitch: int) -> str:
    return f"{NOTE_NAMES[pitch % 12]}{pitch // 12 - 1}"


def tempo(beats, duration: float) -> dict:
    """BPM from beat times, and how far to trust it.

    A single instrument rests, so the distance between two of its beats is often two or three beats of the music. This looks for the one
    period that explains most distances as 1 to 4 of itself, more than chance would. (A short period explains anything by chance, so chance
    is subtracted.) The mean over all fitting distances also removes the detector's 20 ms raster.
    `steady` is the share of distances explained; `coverage` is how much of the song lies between fitting beats.
    """
    beats = np.asarray(beats, float)
    if len(beats) < 8:
        return {"bpm": None, "beats": len(beats), "steady": None, "coverage": None, "trust": "none", "why": "fewer than 8 beats heard"}
    gaps = np.diff(beats)

    def fit(period):
        k = np.clip(np.round(gaps / period), 1, 4)
        slack = max(0.021, 0.04 * period)
        return k, np.abs(gaps - k * period) <= slack, 2 * slack / period
    periods = 60 / np.arange(40, 240, 0.25)
    scores = [ok.mean() - chance for _, ok, chance in map(fit, periods)]
    best = periods[int(np.argmax(scores))]
    for _ in range(3):      # a wider window here: a narrow one drops the raster's steps on one side only, and the mean drifts
        k = np.clip(np.round(gaps / best), 1, 4)
        near = np.abs(gaps - k * best) <= max(0.035, 0.08 * best)
        if near.any():
            best = gaps[near].sum() / k[near].sum()
    k, ok, _ = fit(best)
    steady, coverage = float(ok.mean()), float(gaps[ok].sum() / duration)
    trust = "high" if steady >= 0.9 and coverage >= 0.6 else "medium" if steady >= 0.7 and coverage >= 0.25 else "low"
    return {"bpm": round(60 / float(best), 2), "beats": len(beats), "steady": round(steady, 3), "coverage": round(min(1.0, coverage), 3), "trust": trust}


def compare(track: dict, track_beats, mix: dict, mix_beats, window: float = 0.07) -> dict:
    """How a track's own beats relate to those of the whole song. Both are kept; neither is corrected."""
    if not track["bpm"] or not mix["bpm"]:
        return {"relation": "unknown", "beats_shared": None}
    mix_beats, track_beats = np.asarray(mix_beats, float), np.asarray(track_beats, float)
    shared = float((np.abs(track_beats[:, None] - mix_beats[None, :]).min(axis=1) <= window).mean())
    ratio = track["bpm"] / mix["bpm"]
    names = {1.0: "same", 0.5: "half", 2.0: "double", 1.5: "three against two", 2 / 3: "two against three"}
    relation = next((name for r, name in names.items() if abs(ratio / r - 1) <= 0.03), "different")
    return {"relation": relation, "beats_shared": round(shared, 3)}


def phases(beats, downbeats, agree: int = 3) -> tuple[np.ndarray, bool]:
    """For each beat, its place 0..3 in a group of four, starting on the bars' first beats where those can be heard.

    The grouping moves only when `agree` downbeats in a row ask for the same new place, so a single misheard one changes nothing.
    Returns the places and whether downbeats decided them at all (if not, groups simply count from the first beat).
    """
    beats = np.asarray(beats, float)
    down = sorted({int(np.abs(beats - d).argmin()) for d in downbeats}) if len(beats) else []
    want = [i % BEATS for i in down]
    runs = [(down[k], want[k]) for k in range(len(down) - agree + 1) if len(set(want[k:k + agree])) == 1]
    if not runs:
        return np.arange(len(beats)) % BEATS, False
    offset = np.empty(len(beats), int)
    offset[:] = runs[0][1]                          # before the first agreed bar: count back from it
    for index, value in runs:
        offset[index:] = value
    return (np.arange(len(beats)) - offset) % BEATS, True


def cut(beats, downbeats, duration: float) -> tuple[list[dict], bool]:
    """The whole song, without gaps or overlaps: a lead-in, sequences of four beats, and a tail.

    `kind` is "sequence" (exactly four beats), "short" (fewer: before the first bar, where the bars shift, or at the end), "lead_in" or
    "tail" (no beat was heard there).
    """
    beats = [float(b) for b in beats if 0 <= b < duration]
    if len(beats) < 2:
        return [{"id": "S001", "kind": "lead_in", "start_s": 0.0, "end_s": duration, "beats_s": [], "on_downbeat": False}], False
    place, heard = phases(beats, downbeats)
    step = float(np.median(np.diff(beats)))
    down = np.asarray(list(downbeats), float)
    groups: list[list[int]] = []
    for i, p in enumerate(place):
        if not groups or p == 0 or p != (place[i - 1] + 1) % BEATS:
            groups.append([])
        groups[-1].append(i)
    parts = [] if beats[0] <= 1e-6 else [("lead_in", 0.0, beats[0], [])]
    for g, group in enumerate(groups):
        end = beats[groups[g + 1][0]] if g + 1 < len(groups) else min(duration, beats[group[-1]] + step)
        parts.append(("sequence" if len(group) == BEATS else "short", beats[group[0]], end, [beats[i] for i in group]))
    if parts[-1][2] < duration - 1e-6:
        parts.append(("tail", parts[-1][2], duration, []))
    out = []
    for n, (kind, start, end, inside) in enumerate(parts, 1):
        row = {"id": f"S{n:03d}", "kind": kind, "start_s": round(start, 4), "end_s": round(end, 4), "beats_s": [round(b, 4) for b in inside],
               "on_downbeat": bool(inside and len(down) and np.abs(down - inside[0]).min() < 0.035)}
        if inside:
            row["bpm"] = round(60 * len(inside) / (end - start), 2)
        out.append(row)
    return out, heard


def notes_in(sequence: dict, notes: list[dict]) -> list[dict]:
    """Notes that begin inside a sequence, placed in beats: 0 is its first beat, 2.5 is halfway between the third and the fourth."""
    start, end = sequence["start_s"], sequence["end_s"]
    edges = sequence["beats_s"] + [end] if sequence["beats_s"] else [start, end]
    count = np.arange(len(edges))
    step = (edges[-1] - edges[0]) / max(1, len(edges) - 1)
    out = []
    for n in notes:
        if start <= n["start_s"] < end:
            out.append({"beat": round(float(np.interp(n["start_s"], edges, count)), 3), "beats": round((n["end_s"] - n["start_s"]) / step, 3),
                        "pitch": n["pitch"], "name": n["name"], "velocity": n["velocity"]})
    return out
