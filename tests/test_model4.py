import unittest
import torch
from vgc_pipeline.model4 import Policy4


class TypedPolicyTests(unittest.TestCase):
    def setUp(self):
        torch.set_num_threads(2);torch.manual_seed(17)
        self.model=Policy4({'hidden':32,'action_dim':468,'heads':4,'layers':1}).eval()
        self.obs=torch.randn(1,3073);self.obs[:,-1]=0
        self.hidden=torch.zeros(1,32)

    def test_gate_responds_to_available_replacement_not_only_observation(self):
        actions=torch.randn(1,2,468);mask=torch.ones(1,2,dtype=torch.bool);classes=torch.tensor([[0,1]])
        a,_,_=self.model.forward_batch(self.obs,actions,self.hidden,mask,classes)
        changed=actions.clone();changed[:,1]=torch.randn(468)*5
        b,_,_=self.model.forward_batch(self.obs,changed,self.hidden,mask,classes)
        self.assertGreater(abs(float((a.probs-b.probs).detach()[0,1])),1e-5)

    def test_duplicate_attack_candidates_do_not_dilute_switch_class(self):
        actions=torch.randn(1,2,468);results=[]
        for count in (1,80):
            expanded=torch.cat([actions[:,:1].expand(1,count,468),actions[:,1:]],1)
            dist,_,_=self.model.forward_batch(self.obs,expanded,self.hidden,torch.ones(1,count+1,dtype=torch.bool),torch.tensor([[0]*count+[1]]))
            results.append(float(dist.probs[0,-1].detach()))
        self.assertAlmostEqual(*results,places=6)

    def test_public_opponent_token_changes_preview_distribution(self):
        self.obs[:,-1]=1;actions=torch.randn(1,8,468);mask=torch.ones(1,8,dtype=torch.bool);classes=torch.zeros(1,8,dtype=torch.long)
        a,_,_=self.model.forward_batch(self.obs,actions,self.hidden,mask,classes)
        changed=self.obs.clone();changed[:,1152+6*160:1152+7*160]+=2
        b,_,_=self.model.forward_batch(changed,actions,self.hidden,mask,classes)
        self.assertFalse(torch.allclose(a.probs,b.probs,atol=1e-6))


if __name__=='__main__':unittest.main()
