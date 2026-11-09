import unittest
from vgc_pipeline.ladder_schedule5 import windows
from vgc_pipeline.ladder_v5 import corrected_probabilities


class ScheduleTests(unittest.TestCase):
    def test_two_hour_windows_have_half_hour_breaks_and_fixed_cutoff(self):
        plan = windows(100, 30000)
        self.assertEqual(plan[0], {'start': 100, 'end': 7300})
        self.assertEqual(plan[1]['start'] - plan[0]['end'], 1800)
        self.assertEqual(plan[-1]['end'], 30000)
        self.assertTrue(all(p['end'] - p['start'] <= 7200 for p in plan))

    def test_short_final_window_stops_at_cutoff(self):
        self.assertEqual(windows(100, 101), [{'start': 100, 'end': 101}])
        with self.assertRaises(ValueError):
            windows(100, 100)

    def test_corrections_are_finite_normalized_and_do_not_add_masked_actions(self):
        base = [.6, .4, 0]
        unchanged = corrected_probabilities(base, [{'score': 0}] * 3, [{'score': 0}] * 3)
        self.assertAlmostEqual(unchanged[0], .6)
        changed = corrected_probabilities(base, [{'score': 0}] * 3, [{'score': 0}, {'score': 1}, {'score': 1}])
        self.assertGreater(changed[1], changed[0])
        self.assertEqual(changed[2], 0)
        self.assertAlmostEqual(sum(changed), 1)


if __name__ == '__main__':
    unittest.main()
