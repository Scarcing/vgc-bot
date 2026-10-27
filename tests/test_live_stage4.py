import unittest
from vgc_pipeline.live_stage4 import next_mode, records


class LiveQueueTests(unittest.TestCase):
    def test_busy_challenges_do_not_count_and_allow_ladder_between_retries(self):
        session = {'games': [{'mode': 'challenge', 'result': 'unaccepted_or_busy'}]}
        self.assertEqual(records(session, 'challenge'), [])
        self.assertEqual(next_mode(session, 10, 100, 110), 'search')
        self.assertEqual(next_mode(session, 10, 110, 110), 'challenge')

    def test_exactly_ten_completed_challenges_then_only_ladder(self):
        session = {'games': [{'mode': 'challenge', 'result': 'loss'} for _ in range(9)]}
        session['games'].append({'mode': 'search', 'result': 'win'})
        self.assertEqual(next_mode(session, 10, 100, 0), 'challenge')
        session['games'].append({'mode': 'challenge', 'result': 'win'})
        self.assertEqual(next_mode(session, 10, 100, 0), 'search')


if __name__ == '__main__':
    unittest.main()
