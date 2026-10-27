import sys
from pathlib import Path
import unittest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from vgc_pipeline.evaluate_stage2 import evaluation_jobs,reference_comparisons,pilot_view


class FrozenStage2Tests(unittest.TestCase):
    def test_reference_uses_identical_matchups_seeds_and_seat_pairs(self):
        settings={'seed':142,'games_per_opponent':8,'splits':['validation','test'],
            'opponents':['random','pilot_100k'],'reference_opponents':['random']}
        jobs=evaluation_jobs(settings,{'validation':26,'test':13})
        self.assertEqual(len(jobs),24)
        self.assertEqual(len({j['job_id'] for j in jobs}),24)
        first=[j for j in jobs if j['candidate']=='stage2_final' and j['opponent']=='random']
        second=[j for j in jobs if j['candidate']=='pilot_100k']
        for a,b in zip(first,second):
            for key in ('pair_id','split','swap','team_indices','battle_seed','policy_seed'):
                self.assertEqual(a[key],b[key])
        for a,b in zip(first[::2],first[1::2]):
            self.assertEqual(a['team_indices'],b['team_indices'])
            self.assertEqual(a['battle_seed'],b['battle_seed'])
            self.assertEqual((a['swap'],b['swap']),(0,1))

    def test_reference_difference_excludes_errors_and_incomplete_pairs(self):
        rows=[]
        for candidate,scores in [('stage2_final',[1,1]),('pilot_100k',[0,1])]:
            for score in scores:
                rows.append({'candidate':candidate,'opponent':'random','split':'test','pair_id':'test:0','score':score})
        rows.append({'candidate':'stage2_final','opponent':'random','split':'test','pair_id':'test:1','score':None})
        summary=reference_comparisons(rows,{'reference_opponents':['random'],'bootstrap_samples':100})
        self.assertEqual(summary[0]['complete_matchup_pairs'],1)
        self.assertEqual(summary[0]['score_difference'],.5)
        self.assertEqual(summary[0]['paired_95_interval'],[.5,.5])

    def test_pilot_sees_exact_legacy_prefix(self):
        import numpy as np
        obs=np.arange(2*832).reshape(2,832)
        actions=np.arange(2*3*256).reshape(2,3,256)
        mask=np.ones((2,3),dtype=bool)
        x,y,z=pilot_view((obs,actions,mask))
        self.assertEqual(x.shape,(2,512));self.assertEqual(y.shape,(2,3,128))
        self.assertTrue(np.array_equal(x,obs[:,:512]))
        self.assertTrue(np.array_equal(y,actions[:,:,:128]))
        self.assertIs(z,mask)


if __name__=='__main__': unittest.main()
