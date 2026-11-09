import copy
import json
from pathlib import Path
import tempfile
import unittest

from vgc_pipeline.compare5 import ROOT,Ledger,fixture_jobs,apply_scheduled_pause,manual_control,control
from vgc_pipeline.storage import atomic_json


class FrozenComparisonTests(unittest.TestCase):
    def setUp(self):
        self.cfg={'seed':20261104,'models':{'final':{},'best':{},'baseline':{}}}
        self.teams=[{'id':str(i),'packed':str(i)} for i in range(38)]

    def test_jobs_balance_all_pairs_teams_and_seats(self):
        jobs=fixture_jobs(self.cfg,self.teams,0)
        self.assertEqual(len(jobs),12);self.assertEqual(len({j['job_id'] for j in jobs}),12)
        self.assertTrue(all(j['seed']==jobs[0]['seed'] for j in jobs))
        for pair in {j['pair'] for j in jobs}:
            selected=[j for j in jobs if j['pair']==pair];a=selected[0]['model_a']
            actual=[(j['models'].index(a),j['teams'][j['models'].index(a)]['id']) for j in selected]
            self.assertEqual(len(set(actual)),4)
        first_cycle=[fixture_jobs(self.cfg,self.teams,i)[0]['teams'] for i in range(19)]
        self.assertEqual(len({t['id'] for pair in first_cycle for t in pair}),38)
        self.assertEqual(jobs,fixture_jobs(self.cfg,self.teams,0))

    def test_latched_pause_survives_manual_resume_after_deadline(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as directory:
            out=Path(directory);atomic_json(out/'control.json',{'action':'run'})
            self.assertFalse(apply_scheduled_pause(out,100,99))
            self.assertTrue(apply_scheduled_pause(out,100,100))
            self.assertEqual(control(out)['action'],'pause')
            manual_control(out,'resume',100,101)
            self.assertEqual(control(out)['action'],'run')
            self.assertFalse(apply_scheduled_pause(out,100,100000))
            self.assertEqual(control(out)['action'],'run')

    def test_resume_after_sleep_acknowledges_overdue_schedule(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as directory:
            out=Path(directory);atomic_json(out/'control.json',{'action':'run'})
            manual_control(out,'resume',100,150)
            self.assertTrue(json.loads((out/'scheduled-pause.json').read_text())['applied'])
            self.assertEqual(control(out)['action'],'run')
            self.assertFalse(apply_scheduled_pause(out,100,151))

    def test_schedule_never_overrides_explicit_stop(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as directory:
            out=Path(directory);atomic_json(out/'control.json',{'action':'stop'})
            self.assertTrue(apply_scheduled_pause(out,100,101));self.assertEqual(control(out)['action'],'stop')

    def test_ledger_resume_idempotence_and_balanced_summary(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as directory:
            path=Path(directory)/'results.sqlite3';ledger=Ledger(path)
            jobs=fixture_jobs(self.cfg,self.teams,0);first=jobs[:4]
            for j in first[:3]:ledger.record(j,{'status':'complete','score':1,'requests':10})
            self.assertEqual(ledger.summary()['pairwise'],{})
            ledger.record(first[3],{'status':'complete','score':0,'requests':10})
            ledger.record(first[0],{'status':'complete','score':1,'requests':10})
            summary=ledger.summary();self.assertEqual(summary['completed_games'],4)
            self.assertEqual(summary['pairwise'][first[0]['pair']]['score'],.75)
            ledger.advance(7);ledger.close()
            second=Ledger(path);self.assertEqual(second.cursor(),7);self.assertTrue(second.finished(first[0]['job_id']))
            self.assertEqual(second.summary()['completed_games'],4);second.close()

    def test_failures_are_unscored_and_bounded(self):
        with tempfile.TemporaryDirectory(dir=ROOT/'artifacts') as directory:
            ledger=Ledger(Path(directory)/'results.sqlite3');job=fixture_jobs(self.cfg,self.teams,0)[0]
            for i in range(3):self.assertEqual(ledger.failure(job,'test'),i+1)
            self.assertTrue(ledger.finished(job['job_id']));summary=ledger.summary()
            self.assertEqual(summary['error_games'],1);self.assertEqual(summary['completed_games'],0)
            self.assertEqual(summary['pairwise'],{});ledger.close()


if __name__=='__main__':unittest.main()
