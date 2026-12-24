"""Where a long phrase is cut: at its quietest place, and nothing lost."""
import unittest

import numpy as np

from live import quietest


class PhraseTests(unittest.TestCase):
    def test_cut_is_at_the_quietest_of_the_last_blocks(self):
        phrase = [np.full(8000, .3, np.float32) for _ in range(50)]
        phrase[5] = phrase[5] * 0           # too early: that would send a short piece
        phrase[44] = phrase[44] * .01
        self.assertEqual(quietest(phrase), 44)

    def test_even_a_very_short_phrase_keeps_a_beginning(self):
        for n in (2, 3, 12):
            self.assertTrue(1 <= quietest([np.ones(10, np.float32)] * n) < n)


if __name__ == '__main__':
    unittest.main()
