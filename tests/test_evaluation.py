import sys
from pathlib import Path
import unittest

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
from vgc_pipeline.evaluate import make_jobs, summarize


class EvaluationTests(unittest.TestCase):
    def test_seat_swapped_pairs_share_matchup_and_seed(self):
        cfg={'seed':42,'games_per_opponent':8,'splits':['validation','test'],'opponents':['random','max_power']}
        jobs=make_jobs(cfg,{'validation':16,'test':16})
        self.assertEqual(len(jobs),16)
        for a,b in zip(jobs[::2],jobs[1::2]):
            self.assertEqual(a['team_indices'],b['team_indices'])
            self.assertEqual(a['battle_seed'],b['battle_seed'])
            self.assertEqual((a['swap'],b['swap']),(0,1))
        self.assertEqual(jobs,make_jobs(cfg,{'validation':16,'test':16}))

    def test_errors_are_not_counted_as_losses_or_complete_pairs(self):
        rows=[{'opponent':'random','split':'test','pair_id':'a','score':1},
              {'opponent':'random','split':'test','pair_id':'a','score':0},
              {'opponent':'random','split':'test','pair_id':'b','score':None}]
        summary=summarize(rows,['random'],100)[0]
        self.assertEqual(summary['games'],2)
        self.assertEqual(summary['errors'],1)
        self.assertEqual(summary['complete_pairs'],1)
        self.assertEqual(summary['score'],.5)
        self.assertEqual(summary['paired_95_interval'],[.5,.5])


if __name__=='__main__': unittest.main()
