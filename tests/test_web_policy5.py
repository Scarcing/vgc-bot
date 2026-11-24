import unittest
import torch
from vgc_pipeline.web_policy5 import BattlePolicies


class RecordingModel:
    hidden = 2

    def __init__(self):
        self.seen = []

    def forward_batch(self, obs, actions, hidden, mask, classes):
        self.seen.append(hidden.clone())
        # Returning a changed state makes cross-battle leakage observable.
        dist = torch.distributions.Categorical(logits=torch.zeros(1, 1))
        return dist, None, hidden + obs[0, 0]


class BattlePolicyTests(unittest.TestCase):
    def test_two_human_seats_have_independent_advice_memory(self):
        model = RecordingModel()
        policies = BattlePolicies(model)
        policies.handle({'type': 'start', 'battle': 'a'})
        for seat, value in [('p1', 2), ('p2', 5), ('p1', 3), ('p2', 1)]:
            reply = policies.handle({'type': 'advice', 'battle': 'a', 'seat': seat, 'id': seat,
                                     'observation': [value] + [0] * 3240,
                                     'actions': [[0] * 532], 'action_classes': [0]})
            self.assertEqual(reply['seat'], seat)
        self.assertEqual([state[0, 0].item() for state in model.seen], [0, 0, 2, 5])
        self.assertEqual(policies.hidden['a'][0, 0].item(), 0)
        policies.handle({'type': 'release', 'battle': 'a'})
        self.assertEqual(policies.peer_advice_hidden, {})

    def test_advice_is_separate_does_not_sample_and_releases_its_memory(self):
        model = RecordingModel()
        policies = BattlePolicies(model)
        policies.handle({'type': 'start', 'battle': 'a'})
        def request(kind, amount, reset=False):
            return policies.handle({'type': kind, 'battle': 'a', 'id': 'req', 'reset': reset,
                                    'observation': [amount] + [0] * 3240,
                                    'actions': [[0] * 532], 'action_classes': [0]})
        request('choice', 2)
        rng = torch.get_rng_state().clone()
        reply = request('advice', 3)
        self.assertEqual(reply['type'], 'advice')
        self.assertNotIn('index', reply)
        self.assertTrue(torch.equal(rng, torch.get_rng_state()))
        self.assertEqual(policies.hidden['a'][0, 0].item(), 2)
        self.assertEqual(policies.advice_hidden['a'][0, 0].item(), 3)
        request('advice', 4)
        request('advice', 5, reset=True)
        request('choice', 1)
        self.assertEqual([state[0, 0].item() for state in model.seen], [0, 0, 3, 0, 2])
        policies.handle({'type': 'release', 'battle': 'a'})
        self.assertEqual(policies.advice_hidden, {})
        self.assertEqual(policies.hidden, {})
        with self.assertRaisesRegex(ValueError, 'Unknown battle'):
            request('advice', 1)

    def test_probabilities_come_from_the_same_forward_pass_as_the_sample(self):
        class WeightedModel(RecordingModel):
            def forward_batch(self, obs, actions, hidden, mask, classes):
                self.seen.append(hidden.clone())
                return torch.distributions.Categorical(probs=torch.tensor([[.1, .3, .6]])), None, hidden + 1

        model = WeightedModel()
        policies = BattlePolicies(model)
        policies.handle({'type': 'start', 'battle': 'a'})
        reply = policies.handle({'battle': 'a', 'id': 'request',
                                 'observation': [0] * 3241,
                                 'actions': [[0] * 532] * 3, 'action_classes': [0] * 3})
        self.assertEqual(len(model.seen), 1)
        self.assertIn(reply['index'], range(3))
        for actual, expected in zip(reply['probabilities'], [.1, .3, .6]):
            self.assertAlmostEqual(actual, expected)
        self.assertEqual(policies.hidden['a'][0, 0].item(), 1)

    def test_interleaved_battles_keep_memory_and_response_routing_separate(self):
        model = RecordingModel()
        policies = BattlePolicies(model)
        for battle in ['a', 'b', 'c', 'd']:
            policies.handle({'type': 'start', 'battle': battle})
        with self.assertRaisesRegex(ValueError, 'capacity'):
            policies.handle({'type': 'start', 'battle': 'fifth'})

        def choose(battle, amount):
            return policies.handle({'battle': battle, 'id': battle + '-request',
                                    'observation': [amount] + [0] * 3240,
                                    'actions': [[0] * 532], 'action_classes': [0]})

        for battle, amount in [('a', 1), ('b', 2), ('c', 3), ('d', 4), ('a', 5)]:
            reply = choose(battle, amount)
            self.assertEqual(reply['battle'], battle)
            self.assertEqual(reply['id'], battle + '-request')
            self.assertEqual(reply['probabilities'], [1.0])
            self.assertEqual(reply['index'], 0)
        self.assertEqual([state[0, 0].item() for state in model.seen], [0, 0, 0, 0, 1])
        self.assertEqual({k: v[0, 0].item() for k, v in policies.hidden.items()},
                         {'a': 6, 'b': 2, 'c': 3, 'd': 4})
        policies.handle({'type': 'release', 'battle': 'b'})
        with self.assertRaisesRegex(ValueError, 'Unknown battle'):
            choose('b', 10)
        policies.handle({'type': 'start', 'battle': 'replacement'})
        choose('replacement', 10)
        self.assertEqual(model.seen[-1][0, 0].item(), 0)
        self.assertEqual(policies.hidden['a'][0, 0].item(), 6)


if __name__ == '__main__':
    unittest.main()
