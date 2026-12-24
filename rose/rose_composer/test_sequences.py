"""The composer's arithmetic, on songs whose right answer is known."""
import unittest

import numpy as np

from sequences import Grid, bars, compare, cut, notes_in, tempo, tempo_curve, tempo_range


def raster(times):
    return [round(t * 50) / 50 for t in times]      # the beat detector's 20 ms raster


class Tempo(unittest.TestCase):
    def test_the_raster_does_not_spoil_the_tempo(self):
        for bpm in (73, 97.3, 124, 125, 128, 171):
            got = tempo(raster(np.arange(0.4, 60, 60 / bpm)), 60)
            self.assertAlmostEqual(got["bpm"], bpm, delta=0.2)
            self.assertEqual(got["trust"], "high")

    def test_too_little_is_said_not_guessed(self):
        self.assertIsNone(tempo([1, 2, 3], 60)["bpm"])

    def test_a_pause_lowers_coverage_not_the_tempo(self):
        beats = np.concatenate([np.arange(0, 10, 0.5), np.arange(50, 60, 0.5)])
        got = tempo(beats, 60)
        self.assertEqual(got["bpm"], 120)
        self.assertLess(got["coverage"], 0.4)
        self.assertNotEqual(got["trust"], "high")

    def test_an_instrument_that_skips_beats_still_has_its_tempo(self):
        beats = np.arange(0.3, 120, 60 / 125)
        keep = np.random.default_rng(3).random(len(beats)) > 0.45
        got = tempo(raster(beats[keep]), 120)
        self.assertAlmostEqual(got["bpm"], 125, delta=0.6)
        self.assertGreater(got["steady"], 0.85)

    def test_random_beats_are_not_trusted(self):
        beats = np.cumsum(np.random.default_rng(1).uniform(0.2, 1.4, 60))
        self.assertEqual(tempo(beats, beats[-1])["trust"], "low")

    def test_half_time_is_named(self):
        mix, half = np.arange(0, 60, 0.5), np.arange(0, 60, 1.0)
        self.assertEqual(compare(tempo(half, 60), half, tempo(mix, 60), mix), {"relation": "half", "beats_shared": 1.0})


class Cut(unittest.TestCase):
    def whole(self, rows, duration):
        self.assertEqual(rows[0]["start_s"], 0)
        self.assertAlmostEqual(rows[-1]["end_s"], duration, places=3)
        for a, b in zip(rows, rows[1:]):
            self.assertEqual(a["end_s"], b["start_s"])
        for r in rows:
            self.assertEqual(r["kind"] == "sequence", len(r["beats_s"]) == 4)

    def test_begins_on_the_bar_after_a_pickup(self):
        beats = np.arange(0.5, 20, 0.5)
        rows, heard = cut(beats, beats[2::4], 20)
        self.whole(rows, 20)
        self.assertTrue(heard)
        self.assertEqual([r["kind"] for r in rows[:3]], ["lead_in", "short", "sequence"])
        self.assertTrue(all(r["on_downbeat"] for r in rows if r["kind"] == "sequence"))
        self.assertEqual(rows[2]["bpm"], 120)

    def test_one_misheard_bar_moves_nothing(self):
        beats = np.arange(0, 40, 0.5)
        down = list(beats[::4])
        down[5] = beats[21]
        rows, _ = cut(beats, down, 40)
        self.whole(rows, 40)
        self.assertEqual({r["kind"] for r in rows}, {"sequence"})

    def test_a_bar_of_two_shifts_the_rest_and_is_marked_short(self):
        beats = np.arange(0, 40, 0.5)
        rows, _ = cut(beats, np.concatenate([beats[0:40:4], beats[42::4]]), 40)
        self.whole(rows, 40)
        self.assertEqual([len(r["beats_s"]) for r in rows if r["kind"] == "short"], [2, 2])
        self.assertTrue(all(r["on_downbeat"] for r in rows if r["kind"] == "sequence"))

    def test_without_downbeats_it_counts_from_the_first_beat_and_says_so(self):
        rows, heard = cut(np.arange(0, 8, 0.5), [], 8)
        self.whole(rows, 8)
        self.assertFalse(heard)
        self.assertEqual(len(rows), 4)

    def test_no_beats_at_all(self):
        rows, heard = cut([], [], 5)
        self.assertEqual((len(rows), rows[0]["kind"], heard), (1, "lead_in", False))

    def test_every_note_lands_in_exactly_one_sequence_at_its_beat(self):
        beats = np.arange(0.5, 20, 0.5)
        rows, _ = cut(beats, beats[::4], 20)
        notes = [{"start_s": t, "end_s": t + 0.25, "pitch": 60, "name": "C4", "velocity": 90} for t in np.arange(0, 20, 0.25)]
        placed = [notes_in(r, notes, Grid(beats, notes)) for r in rows]
        self.assertEqual(sum(map(len, placed)), len(notes))
        self.assertEqual([n["beat"] for n in placed[1]], [0, 0.5, 1, 1.5, 2, 2.5, 3, 3.5])
        self.assertEqual(placed[1][0]["beats"], 0.5)


class Rose(unittest.TestCase):
    """What she asked for on 24 December 2026."""

    def test_a_waltz_keeps_its_three_and_a_piece_in_seven_all_seven(self):
        for metre in (3, 4, 5, 7):
            beats = np.arange(0.5, 60, 0.4)
            rows, found = bars(beats, beats[2::metre], 60)
            self.assertEqual((found["beats_per_bar"], found["share"]), (metre, 1.0))
            self.assertEqual({r["beats"] for r in rows[:-1]}, {metre})
        self.assertTrue(found["heard"])
        self.assertFalse(bars(beats, np.sort(np.concatenate([beats[::7], beats[3::7], beats[4::7]])), 60)[1]["heard"])   # 3, 1, 3: no metre
        rows, heard = cut(beats, beats[2::3], 60)       # fours remain a working unit, counted from the first bar
        self.assertFalse(heard)
        self.assertEqual([len(r["beats_s"]) for r in rows[:3]], [0, 2, 4])

    def test_a_tempo_that_breathes_is_shown_and_not_averaged_away(self):
        t, beats = 0.0, []
        while t < 120:
            beats.append(t)
            t += 60 / (60 + 20 * np.sin(2 * np.pi * t / 40))
        got = tempo_range(tempo_curve(beats))
        self.assertTrue(got["elastic"])
        self.assertLess(got["slow"], 45)
        self.assertGreater(got["fast"], 75)
        self.assertFalse(tempo_range(tempo_curve(raster(np.arange(0, 60, 60 / 124))))["elastic"])

    def test_the_original_stays_beside_the_quantised(self):
        beats = np.arange(0.5, 20, 0.5)
        notes = [{"start_s": b + 0.125 + 0.01, "end_s": b + 0.3, "pitch": 60, "name": "C4", "velocity": 90} for b in beats[:-1]]
        rows, _ = cut(beats, beats[::4], 20)
        note = notes_in(rows[1], notes, Grid(beats, notes))[0]
        self.assertEqual((note["beat"], note["beat_quantised"], note["late_ms"]), (0.27, 0.25, 10.0))

    def test_triplets_are_not_forced_into_fours(self):
        beats = np.arange(0.5, 40, 0.9)
        rng = np.random.default_rng(5)
        notes = [{"start_s": b + 0.3 * k + rng.normal(0, 0.012)} for b in beats[:-1] for k in range(3)]
        grid = Grid(beats, notes)
        self.assertEqual(grid.divisions, 3)
        self.assertGreater(grid.fit, 0.7)

    def test_a_song_that_swings_is_not_called_triplets(self):
        beats = np.arange(0.5, 40, 0.47)
        rng = np.random.default_rng(6)
        grid = Grid(beats, [{"start_s": b + 0.47 * k + rng.normal(0, 0.01)} for b in beats[:-1] for k in (0.17, 0.6)])
        self.assertFalse(grid.clear)
        self.assertEqual(grid.divisions, 4)


if __name__ == "__main__":
    unittest.main()
