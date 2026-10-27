import sys
from pathlib import Path
import unittest
import torch

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from vgc_pipeline.model import Policy
from vgc_pipeline.model3 import Policy3,migrate_stage2,gae_trajectory


class MomentumModelTests(unittest.TestCase):
    def test_class_mass_is_not_diluted_by_duplicate_attack_targets(self):
        torch.manual_seed(11);model=Policy3({'observation_dim':9,'action_dim':5,'hidden':8})
        obs=torch.randn(1,9);hidden=torch.zeros(1,8);attack=torch.randn(1,1,5);switch=torch.randn(1,1,5)
        probabilities=[]
        for n in (2,100):
            actions=torch.cat([attack.expand(1,n,5),switch],dim=1);mask=torch.ones(1,n+1,dtype=torch.bool)
            classes=torch.tensor([[0]*n+[1]])
            dist,_,_=model.forward_batch(obs,actions,hidden,mask,classes)
            probabilities.append(float(dist.probs[0,-1].detach()))
            self.assertTrue(torch.isfinite(dist.entropy()).all())
        self.assertAlmostEqual(*probabilities,places=6)

    def test_migration_preserves_old_behavior_inside_class_and_grows_new_units(self):
        torch.manual_seed(12);old=Policy({'observation_dim':9,'action_dim':5,'hidden':8})
        model=Policy3({'observation_dim':13,'action_dim':7,'hidden':16});migrate_stage2(model,old.state_dict())
        obs=torch.randn(1,9);actions=torch.randn(6,5);hidden=torch.randn(1,8)
        a,v,h=old(obs,actions,hidden)
        padded_obs=torch.cat([obs,torch.randn(1,4)],dim=-1);padded_actions=torch.cat([actions,torch.randn(6,2)],dim=-1)[None]
        b,w,j=model.forward_batch(padded_obs,padded_actions,torch.cat([hidden,torch.zeros(1,8)],dim=-1),torch.ones(1,6,dtype=torch.bool),torch.zeros(1,6,dtype=torch.long))
        self.assertTrue(torch.allclose(a.probs,b.probs[0],atol=1e-6));self.assertTrue(torch.allclose(v,w[0],atol=1e-6));self.assertTrue(torch.allclose(h,j[:,:8],atol=1e-6))
        self.assertGreater(float(j[:,8:].abs().sum().detach()),0)
        loss=-b.log_prob(torch.tensor([1])).mean()+(w-1).square().mean();loss.backward()
        self.assertGreater(float(model.value.weight.grad[:,8:].abs().sum()),0)

    def test_potential_shaping_has_no_cycle_bonus(self):
        gamma=.97
        trajectory=[{'turn':i,'potential':p,'value':0.} for i,p in enumerate([.2,.8,.2,.8,.2])]
        gae_trajectory(trajectory,1,gamma,1,.3)
        shaped=sum(gamma**i*s['shaped_reward'] for i,s in enumerate(trajectory))
        self.assertAlmostEqual(shaped,gamma**4-.3*.2,places=7)

    def test_terminal_rewards_keep_wins_and_losses_separate(self):
        for reward in (-1,1):
            trajectory=[{'turn':0,'potential':0.,'value':0.},{'turn':1,'potential':.3,'value':0.}]
            gae_trajectory(trajectory,reward,.99,1,.2)
            self.assertAlmostEqual(trajectory[0]['return'],.99*reward,places=7)


if __name__=='__main__':unittest.main()
