import copy
import json
import os
from pathlib import Path
import random
import sys
from types import SimpleNamespace
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import numpy as np
import torch
from vgc_pipeline import __main__ as base
from vgc_pipeline.bridge import Bridge
from vgc_pipeline.model5 import Policy5
from vgc_pipeline.model6 import Policy6,migrate_stage5
from vgc_pipeline.stage5 import packed3
from vgc_pipeline.stage6 import Stage6,WindowPaused,set_winner

ROOT=Path(__file__).resolve().parents[1]


class Stage6Tests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(2)
        cls.config=json.loads((ROOT/'configs/stage6-20261120.json').read_text())
        cls.pool=json.loads((ROOT/cls.config['corpus_path']).read_text())['train']

    def preview(self,teams):
        worker=Bridge(self.config['node'],ROOT,ROOT/'artifacts/test-stage6.log',script='tools/stage6_bridge.cjs')
        try:
            worker.send({'type':'start','teams':teams,'seed':[1,2,3,4],'baseline_seats':[]})
            while True:
                msg=worker.receive()
                if msg.get('seat')=='p1':return msg
        finally:worker.close()

    def test_public_sheet_visible_but_exact_stats_hidden_in_bridge(self):
        own,foe=[t['packed'] for t in self.pool[:2]]
        changed=foe.split(']');f=changed[0].split('|');f[5]='Docile';f[6]='0,0,0,0,0,0';changed[0]='|'.join(f)
        a=self.preview([own,foe]);b=self.preview([own,']'.join(changed)])
        self.assertEqual(a['observation'],b['observation'])
        self.assertEqual(a['actions'],b['actions'])
        self.assertEqual(len(a['observation']),3945)
        self.assertTrue(all(len(x)==532 for x in a['actions']))
        changed=foe.split(']');f=changed[0].split('|');f[2]='';changed[0]='|'.join(f)
        c=self.preview([own,']'.join(changed)])
        self.assertNotEqual(a['observation'][3241:],c['observation'][3241:])
        tokens=np.asarray(a['observation'][2160:3168]).reshape(6,168)
        # Public enemy move tokens are populated; exact stat fields remain zero.
        self.assertTrue(np.any(tokens[:,72:]))
        self.assertTrue(np.all(tokens[:,24:29]==0))

    def test_migration_preserves_logits_and_new_inputs_can_learn(self):
        cfg={'hidden':32,'heads':4,'layers':1,'action_dim':532}
        old=Policy5(cfg);new=Policy6(cfg);migrate_stage5(new,old.state_dict())
        msg=self.preview([t['packed'] for t in self.pool[:2]])
        obs,actions,mask,classes=packed3(torch,[msg],'cpu');hidden=torch.zeros(1,32)
        d1,v1,h1=old.forward_batch(obs[:,:3241],actions,hidden,mask,classes)
        d2,v2,h2=new.forward_batch(obs,actions,hidden,mask,classes)
        self.assertTrue(torch.allclose(d1.logits,d2.logits))
        self.assertTrue(torch.allclose(v1,v2));self.assertTrue(torch.allclose(h1,h2))
        loss=-d2.log_prob(torch.tensor([0])).sum()+v2.square().sum();loss.backward()
        self.assertTrue(torch.isfinite(new.open_info.weight.grad).all())
        self.assertGreater(float(new.open_info.weight.grad.abs().sum()),0)

    def test_first_to_two(self):
        self.assertIsNone(set_winner({'p1':1,'p2':1},2))
        self.assertEqual(set_winner({'p1':2,'p2':1},3),'Learner1')
        self.assertEqual(set_winner({'p1':0,'p2':2},2),'Learner2')

    def test_deadline_is_a_persistent_pause(self):
        from vgc_pipeline.storage import atomic_json
        previous=(base.RUN,base.CONTROL)
        out=ROOT/'artifacts/test-stage6-deadline';out.mkdir(exist_ok=True)
        try:
            base.RUN=out;base.CONTROL=out/'control.json'
            atomic_json(out/'window.json',{'pause_at_unix':0})
            called=[]
            trainer=SimpleNamespace(checkpoint=lambda:called.append('checkpoint'))
            with self.assertRaises(WindowPaused):Stage6.controls(trainer)
            self.assertEqual(called,['checkpoint'])
            self.assertEqual(json.loads(base.CONTROL.read_text())['action'],'pause')
        finally:base.RUN,base.CONTROL=previous

    def test_full_bo3_fixed_teams_cross_game_memory_and_ppo_update(self):
        torch.manual_seed(65)
        cfg=copy.deepcopy(self.config);cfg['model'].update(hidden=32,layers=1)
        cfg['training'].update(ppo_epochs=1,minibatch_sequences=8)
        trainer=Stage6.__new__(Stage6);trainer.config=cfg;trainer.torch=torch;trainer.device='cpu'
        trainer.policy=Policy6(cfg['model']);trainer.frozen=Policy6(cfg['model']);trainer.mentor=Policy5(cfg['model'])
        trainer.frozen.load_state_dict(trainer.policy.state_dict());trainer.rng=random.Random(65)
        trainer.optimizer=torch.optim.Adam(trainer.policy.parameters(),lr=.001)
        trainer.controls=lambda *_:None;trainer.duty=SimpleNamespace(finish=lambda *_:None)
        trainer.decisions=2000000;trainer.learner_decisions=0;trainer.updates=0;trainer.supervised_updates=0
        trainer.unavailable_choices=0;trainer.statistics={'preview_choices':0,'move_requests':0,'hard_switch_orders':0,'pivot_move_orders':0}
        worker=Bridge(cfg['node'],ROOT,ROOT/'artifacts/test-stage6-bo3.log',script='tools/stage6_bridge.cjs')
        class Recorded:
            def __init__(self):self.starts=[];self.ends=0
            def send(self,msg):
                if msg['type']=='start':self.starts.append(copy.deepcopy(msg))
                worker.send(msg)
            def receive(self):
                msg=worker.receive()
                if msg['type']=='end':
                    self.ends+=1;msg['winner']='Learner2' if self.ends==2 else 'Learner1'
                return msg
        recorded=Recorded();trainer.workers=[recorded]
        try:states=trainer.rollout(['self'],self.pool,bo3=True,
                                 plans=[{'teams':self.pool[:2],'seat':'p1'}])
        finally:worker.close()
        state=states[0]
        self.assertEqual(state['games_played'],3);self.assertEqual(state['winner'],'Learner1')
        self.assertEqual(len(recorded.starts),3)
        self.assertTrue(all(s['teams']==recorded.starts[0]['teams'] for s in recorded.starts))
        self.assertEqual([s['new_set'] for s in recorded.starts],[True,False,False])
        for seat in ('p1','p2'):
            previews=[x for x in state['histories'][seat] if x['observation'][3168]]
            self.assertEqual(len(previews),3)
            self.assertTrue(np.any(previews[1]['hidden']))
            self.assertGreater(previews[1]['turn'],previews[0]['turn'])
        before=trainer.policy.open_info.weight.detach().clone();trainer.update_batch(states)
        self.assertGreater(trainer.updates,0);self.assertTrue(np.isfinite(trainer.last_loss))
        self.assertFalse(torch.equal(before,trainer.policy.open_info.weight))


if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(Stage6Tests))
    sys.stdout.flush();sys.stderr.flush();os._exit(0 if result.wasSuccessful() else 1)
