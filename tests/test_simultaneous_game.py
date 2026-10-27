import unittest
from vgc_pipeline.simultaneous_game import solve


class SimultaneousGameTests(unittest.TestCase):
    def test_matching_pennies_needs_mixed_strategy(self):
        result = solve([[1, -1], [-1, 1]])
        self.assertAlmostEqual(result['row_strategy'][0], .5)
        self.assertLess(result['equilibrium_gap'], 1e-8)

    def test_dominated_stay_action_is_not_saved_by_single_best_reply(self):
        # Columns stand for two legal opposing joint actions, not a predicted fixed move.
        result = solve([[-1, -.8], [.2, .1], [.4, -1]], iterations=8000)
        self.assertGreater(result['row_strategy'][1], .98)
        self.assertLess(result['equilibrium_gap'], .02)

    def test_dominant_win_and_invalid_inputs(self):
        result = solve([[1, 1], [-1, 0]])
        self.assertGreater(result['row_strategy'][0], .99)
        for matrix in ([], [[float('nan')]], [[float('inf')]]):
            with self.assertRaises(ValueError):
                solve(matrix)


if __name__ == '__main__':
    unittest.main()
