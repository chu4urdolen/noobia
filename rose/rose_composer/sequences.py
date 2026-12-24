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


def tempo_curve(beats, window: int = 6) -> list[list[float]]:
    """[seconds, BPM] at every beat, each from the few beats around it: where the music hurries and where it waits."""
    beats = np.asarray(beats, float)
    out = []
    for i in range(len(beats) if len(beats) > window else 0):
        a = max(0, min(i - window // 2, len(beats) - 1 - window))
        out.append([round(float(beats[i]), 3), round(60 * window / float(beats[a + window] - beats[a]), 1)])
    return out


def tempo_range(curve) -> dict | None:
    """The slowest and fastest tempo it stays at for a while (10th and 90th percentile), and whether that is one tempo or an elastic one."""
    if not curve:
        return None
    low, high = np.percentile([bpm for _, bpm in curve], [10, 90])
    return {"slow": round(float(low), 1), "fast": round(float(high), 1), "elastic": bool(high / low > 1.12)}


def bars(beats, downbeats, duration: float) -> tuple[list[dict], dict]:
    """The bars as heard, each with the beats it really has: a waltz has three. And the metre most of them share."""
    beats = np.asarray(beats, float)
    down = sorted({int(np.abs(beats - d).argmin()) for d in downbeats}) if len(beats) else []
    rows = []
    for n, i in enumerate(down):
        last = n + 1 == len(down)
        end = beats[down[n + 1]] if not last else duration
        rows.append({"id": f"B{n + 1:03d}", "start_s": round(float(beats[i]), 4), "end_s": round(float(end), 4),
                     "beats": int((down[n + 1] if not last else len(beats)) - i)})
    counts = [r["beats"] for r in rows[:-1]]            # the last one runs into the ending
    if len(counts) < 3:
        return rows, {"heard": False, "beats_per_bar": None, "share": None}
    common = max(set(counts), key=counts.count)
    share = counts.count(common) / len(counts)
    return rows, {"heard": common > 1 and share >= 0.7, "beats_per_bar": common, "share": round(share, 3)}


class Grid:
    """Positions counted in the song's own beats, so that a quantised note still follows a tempo that breathes."""

    def __init__(self, beats, notes=()):
        self.beats = np.asarray(beats, float)
        self.divisions, self.fit, self.clear = 4, None, False
        if len(self.beats) < 2:
            return
        inside = np.array([n["start_s"] for n in notes if self.beats[0] <= n["start_s"] <= self.beats[-1]], float)
        if len(inside) >= 16:
            place = self.at(inside)
            # 1.0 is what notes scattered by chance would give; 0 is every note exactly on the grid
            miss = {d: float(np.abs(place * d - np.round(place * d)).mean() / 0.25) for d in (4, 3)}
            best = min(miss, key=miss.get)
            self.fit = round(max(0.0, 1 - miss[best]), 3)
            self.clear = self.fit >= 0.5        # a song that swings, or beats heard wrongly, fits neither: then quarters, and say so
            self.divisions = best if self.clear else 4

    def at(self, seconds):
        return np.interp(seconds, self.beats, np.arange(len(self.beats)))

    def snap(self, seconds: float):
        """(the quantised time, how many milliseconds late the note really came), or None where no beats are."""
        if len(self.beats) < 2 or not self.beats[0] - 0.05 <= seconds <= self.beats[-1] + 0.05:
            return None
        place = round(float(self.at(seconds)) * self.divisions) / self.divisions
        when = float(np.interp(place, np.arange(len(self.beats)), self.beats))
        return round(when, 4), round(1000 * (seconds - when), 1)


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
    if not runs:        # no bars of four: count in fours from the first bar that was heard, and leave the bars themselves to bars()
        return (np.arange(len(beats)) - (down[0] if down else 0)) % BEATS, False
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


def notes_in(sequence: dict, notes: list[dict], grid: Grid) -> list[dict]:
    """Notes that begin inside a sequence, placed in beats: 0 is its first beat, 2.5 is halfway between the third and the fourth.

    `beat` is as played. `beat_quantised` is the nearest place on the grid, and `late_ms` what lies between them (negative: early).
    """
    start, end = sequence["start_s"], sequence["end_s"]
    edges = sequence["beats_s"] + [end] if sequence["beats_s"] else [start, end]
    count = np.arange(len(edges))
    step = (edges[-1] - edges[0]) / max(1, len(edges) - 1)
    out = []
    for n in notes:
        if start <= n["start_s"] < end:
            snapped = grid.snap(n["start_s"])
            out.append({"beat": round(float(np.interp(n["start_s"], edges, count)), 3), "beats": round((n["end_s"] - n["start_s"]) / step, 3),
                        "pitch": n["pitch"], "name": n["name"], "velocity": n["velocity"],
                        # counted from this sequence's first beat, so a note played just before it may be 0 in the next: then this is 4
                        "beat_quantised": round(float(grid.at(snapped[0]) - grid.at(start)), 3) if snapped and sequence["beats_s"] else None,
                        "late_ms": snapped[1] if snapped else None})
    return out
