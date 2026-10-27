import json
from pathlib import Path
import random
import sys
from types import SimpleNamespace
import unittest
import torch

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from vgc_pipeline.stage4 import Stage4,packed3,tactical_indices
from vgc_pipeline.model4 import Policy4


class TrainingUpdateTests(unittest.TestCase):
    def test_teacher_and_gae_updates_change_weights_with_finite_gradients(self):
        cfg=json.loads((ROOT/'configs/stage4.json').read_text());cfg['training']['minibatch_sequences']=2
        fixtures=json.loads((ROOT/'research/stage4-fixtures.json').read_text())
        torch.set_num_threads(2)
        trainer=Stage4.__new__(Stage4);trainer.torch=torch;trainer.device='cpu';trainer.config=cfg
        trainer.policy=Policy4(cfg['model']);trainer.optimizer=torch.optim.Adam(trainer.policy.parameters(),lr=.001)
        trainer.rng=random.Random(42);trainer.decisions=1000;trainer.updates=0;trainer.supervised_updates=0
        trainer.controls=lambda *args:None;trainer.duty=SimpleNamespace(finish=lambda *_:None)
        for teacher in [True,False]:
            states=[]
            for seat in ['p1','p2']:
                hidden=torch.zeros(1,trainer.policy.hidden);trajectory=[]
                for turn,phase in enumerate(['preview','move','switch','move']):
                    message=fixtures[phase];obs,actions,mask,classes=packed3(torch,[message],'cpu')
                    old_hidden=hidden.squeeze(0).tolist()
                    with torch.no_grad():dist,value,hidden=trainer.policy.forward_batch(obs,actions,hidden,mask,classes);index=int(dist.sample().item())
                    trajectory.append({'observation':message['observation'],'actions':message['actions'],'action_classes':message['action_classes'],
                        'index':index,'logp':float(dist.log_prob(torch.tensor([index])).item()),'value':float(value.item()),
                        'hidden':old_hidden,'turn':turn,'potential':message['potential'],'teacher':tactical_indices(message)})
                states.append({'winner':'Learner1','histories':{seat:trajectory}})
            before=trainer.policy.class_score[0].weight.detach().clone();preview_before=trainer.policy.preview_score[0].weight.detach().clone();trainer.update_batch(states,teacher)
            self.assertGreater(trainer.updates,0);self.assertTrue(torch.isfinite(torch.tensor(trainer.last_loss)))
            self.assertFalse(torch.equal(before,trainer.policy.class_score[0].weight))
            self.assertFalse(torch.equal(preview_before,trainer.policy.preview_score[0].weight))
            self.assertTrue(all(p.grad is None or torch.isfinite(p.grad).all() for p in trainer.policy.parameters()))


if __name__=='__main__':unittest.main()
