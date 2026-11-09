import copy
import hashlib
import json
import random
from pathlib import Path
from types import SimpleNamespace
import unittest

import numpy as np
import torch

from vgc_pipeline.bridge import Bridge
from vgc_pipeline.model4 import Policy4
from vgc_pipeline.model5 import Policy5,migrate_stage4
from vgc_pipeline.stage5 import Stage5,packed3,tactical_indices,WindowComplete
from vgc_pipeline.curriculum5 import candidate_indices,conditional_preview_loss
from vgc_pipeline.stage5_supervisor import Heartbeat,deadline_for

ROOT=Path(__file__).resolve().parents[1]


class CorrectedTrainingTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(2)
        cls.cfg=json.loads((ROOT/'configs/stage5-20261030.json').read_text())
        cls.pool=json.loads((ROOT/'data/curated-stage3/corpus.json').read_text())['train']
        cls.fixtures={}
        b=Bridge(cls.cfg['node'],ROOT,ROOT/'artifacts/test-stage5.log',script='tools/stage5_bridge.cjs')
        try:
            b.send({'type':'start','teams':[t['packed'] for t in cls.pool[:2]],'seed':[1,2,3,4],'audit':True,
                'scenario':{'theme':'varied_hp','seat':'p1','own_hp':.4,'foe_hp':.8}})
            for _ in range(8):
                m=b.receive()
                if m['type']=='request':
                    cls.fixtures.setdefault(m['phase'],m)
                    b.send({'type':'choose','seat':m['seat'],'id':m['id'],'index':0})
        finally:b.close()

    def small_model(self):
        cfg={'hidden':32,'heads':4,'layers':1,'action_dim':532}
        return Policy5(cfg)

    def test_dimensions_hp_and_legal_choices(self):
        for phase,m in self.fixtures.items():
            self.assertEqual(len(m['observation']),3241)
            self.assertTrue(all(len(a)==532 for a in m['actions']))
            self.assertTrue(np.isfinite(m['observation']).all())
            self.assertTrue(np.isfinite(m['actions']).all())
        m=self.fixtures['move'];p=m['evidence']['request']['side']['pokemon'][0]
        current,total=map(int,p['condition'].split('/'))
        self.assertLess(current/total,.81)
        self.assertGreater(current,0)

    def test_skipping_unused_baseline_features_preserves_corrected_inputs(self):
        outputs=[]
        for seats in [['p1','p2'],[]]:
            b=Bridge(self.cfg['node'],ROOT,ROOT/'artifacts/test-stage5-fast-path.log',script='tools/stage5_bridge.cjs')
            try:
                b.send({'type':'start','teams':[t['packed'] for t in self.pool[:2]],'seed':[1,2,3,4],'baseline_seats':seats})
                messages=[]
                for _ in range(6):
                    m=b.receive();messages.append(m)
                    b.send({'type':'choose','seat':m['seat'],'id':m['id'],'index':0})
                outputs.append(messages)
            finally:b.close()
        for first,second in zip(*outputs):
            for key in ('observation','actions','choices','teacher_v5','tactical','action_classes'):
                self.assertEqual(first[key],second[key])
            self.assertNotIn('baseline4',second)

    def test_baseline_encoder_exact_and_hidden_opponent_item_private(self):
        own,foe=[t['packed'] for t in self.pool[:2]]
        changed=foe.split(']');fields=changed[0].split('|');fields[2]='';changed[0]='|'.join(fields)
        results=[]
        for script,opponent in [('tools/stage4_bridge.cjs',foe),('tools/stage5_bridge.cjs',foe),('tools/stage5_bridge.cjs',']'.join(changed))]:
            b=Bridge(self.cfg['node'],ROOT,ROOT/'artifacts/test-stage5-parity.log',script=script)
            try:
                b.send({'type':'start','teams':[own,opponent],'seed':[1,2,3,4]})
                while True:
                    m=b.receive()
                    if m['seat']=='p1':results.append(m);break
            finally:b.close()
        for key in ('observation','actions','action_classes'):
            self.assertEqual(results[0][key],results[1]['baseline4'][key])
            self.assertEqual(results[1][key],results[2][key])

    def test_migration_preserves_battle_weights_and_resets_preview(self):
        old=Policy4({'hidden':32,'heads':4,'layers':1,'action_dim':468})
        model=self.small_model();migrate_stage4(model,old.state_dict())
        self.assertTrue(torch.equal(model.score[0].weight,old.score[0].weight))
        self.assertTrue(torch.equal(model.memory.weight_hh,old.memory.weight_hh))
        self.assertTrue(torch.equal(model.action[0].weight[:,:468],old.action[0].weight))
        self.assertEqual(int(torch.count_nonzero(model.action[0].weight[:,468:])),0)
        self.assertEqual(int(torch.count_nonzero(model.beliefs.weight)),0)
        message=self.fixtures['preview'];obs,actions,mask,classes=packed3(torch,[message],'cpu')
        dist,_,_=model.forward_batch(obs,actions,torch.zeros(1,32),mask,classes)
        self.assertTrue(torch.allclose(dist.probs,torch.full_like(dist.probs,1/len(message['choices']))))

    def test_preview_teacher_covers_subsets_and_distinct_leads(self):
        m=self.fixtures['preview'];indices=candidate_indices(m,[1]*len(m['choices']))
        self.assertEqual(len(indices),30)
        groups={}
        for i in indices:
            c=m['choices'][i][5:];groups.setdefault(''.join(sorted(c)),set()).add(''.join(sorted(c[:2])))
        self.assertEqual(len(groups),15)
        self.assertTrue(all(len(v)==2 for v in groups.values()))
        logits=torch.zeros(5,requires_grad=True)
        loss=conditional_preview_loss(torch,logits,[1,3],[0,4],[4,4],.12);loss.backward()
        self.assertEqual(float(logits.grad[0]),0)
        self.assertLess(float(logits.grad[3]),0)
        self.assertGreater(float(logits.grad[1]),0)

    def test_ppo_and_preview_updates_change_new_inputs_with_finite_gradients(self):
        trainer=Stage5.__new__(Stage5);trainer.torch=torch;trainer.device='cpu';trainer.config=copy.deepcopy(self.cfg)
        trainer.config['training'].update(minibatch_sequences=2,ppo_epochs=1)
        trainer.policy=self.small_model();trainer.optimizer=torch.optim.Adam(trainer.policy.parameters(),lr=.001)
        trainer.rng=random.Random(42);trainer.decisions=1000;trainer.updates=0;trainer.supervised_updates=0
        trainer.controls=lambda *_:None;trainer.duty=SimpleNamespace(finish=lambda *_:None)
        states=[]
        for seat in ['p1','p2']:
            hidden=torch.zeros(1,32);trajectory=[]
            for turn,phase in enumerate(['preview','move','move']):
                m=self.fixtures[phase];obs,actions,mask,classes=packed3(torch,[m],'cpu');initial=hidden.squeeze(0).tolist()
                with torch.no_grad():dist,value,hidden=trainer.policy.forward_batch(obs,actions,hidden,mask,classes);index=int(dist.sample())
                trajectory.append({'observation':m['observation'],'actions':m['actions'],'action_classes':m['action_classes'],
                    'index':index,'logp':float(dist.log_prob(torch.tensor([index]))),'value':float(value),'hidden':initial,
                    'turn':turn,'potential':m['potential'],'teacher':None if phase=='preview' else tactical_indices(m)})
            states.append({'winner':'Learner1','histories':{seat:trajectory}})
        old=trainer.policy.beliefs.weight.detach().clone();trainer.update_batch(states)
        self.assertGreater(trainer.updates,0);self.assertTrue(np.isfinite(trainer.last_loss))
        self.assertFalse(torch.equal(old,trainer.policy.beliefs.weight))
        message=self.fixtures['preview'];indices=candidate_indices(message,[1]*len(message['choices']))
        record={k:message[k] for k in ('observation','actions','action_classes')}
        record.update(indices=indices,scores=[0,4]*15,games=[4]*30)
        trainer.preview_data=[record];trainer.preview_updates=0
        before=trainer.policy.preview_score[2].weight.detach().clone();trainer.train_preview_teacher()
        self.assertEqual(trainer.preview_updates,1)
        self.assertFalse(torch.equal(before,trainer.policy.preview_score[2].weight))
        self.assertTrue(all(p.grad is None or torch.isfinite(p.grad).all() for p in trainer.policy.parameters()))

    def test_curriculum_uses_only_train_teams_and_valid_forced_preview(self):
        trainer=Stage5.__new__(Stage5);trainer.config=self.cfg;trainer.rng=random.Random(6);trainer.curriculum_counts={}
        ids={t['id'] for t in self.pool}
        for _ in range(100):
            teams,seat,theme,forced,scenario=trainer.plan_training_game(self.pool,False)
            self.assertTrue(all(t['id'] in ids for t in teams))
            if scenario:
                for order in forced.values():self.assertEqual(len(set(order[5:])),4)
                self.assertGreater(scenario['own_hp'],0)
        self.assertEqual(set(trainer.curriculum_counts),{'natural','conversion','anti_steel','switch_pressure','varied_hp'})

    def test_transient_missing_status_never_resets_last_good_heartbeat(self):
        h=Heartbeat(0,1000);h.observe({'pid':1,'updated_at_unix':1119},{1},119)
        h.observe({},set(),121);self.assertEqual(h.age(121),2)
        h.observe({'pid':9,'updated_at_unix':1120},{1},125);self.assertEqual(h.age(125),6)
        h.observe({'pid':1,'updated_at_unix':1119},{1},126);self.assertEqual(h.age(126),7)
        self.assertGreater(h.age(240),120)

    def test_absolute_deadline_unchanged_on_restart(self):
        self.assertEqual(deadline_for(self.cfg,self.cfg['window_end_unix']-3600),1793577600)
        with self.assertRaises(WindowComplete):Stage5.controls(SimpleNamespace(deadline=0))


if __name__=='__main__':unittest.main()
