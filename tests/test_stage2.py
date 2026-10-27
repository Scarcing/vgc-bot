import json
from pathlib import Path
import sys
import unittest

import torch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from vgc_pipeline.model import Policy
from vgc_pipeline.stage2 import packed_inputs, teacher_indices
from vgc_pipeline.resources import ResourceMonitor
from vgc_pipeline.bridge import Bridge


class Stage2Tests(unittest.TestCase):
    def test_padded_batch_matches_independent_policy_and_gradient(self):
        torch.manual_seed(7)
        torch.set_num_threads(2)
        model=Policy({'observation_dim':9,'action_dim':5,'hidden':8})
        messages=[{'observation':torch.randn(9).tolist(),'actions':torch.randn(n,5).tolist()} for n in (3,7,1)]
        obs,actions,mask=packed_inputs(torch,messages,'cpu')
        hidden=torch.randn(3,8)
        batch,values,new_hidden=model.forward_batch(obs,actions,hidden,mask)
        for i,m in enumerate(messages):
            single,v,h=model(obs[i:i+1],torch.tensor(m['actions']),hidden[i:i+1])
            self.assertTrue(torch.allclose(batch.probs[i,:len(m['actions'])],single.probs,atol=1e-6))
            self.assertTrue(torch.allclose(values[i],v,atol=1e-6))
            self.assertTrue(torch.allclose(new_hidden[i],h.squeeze(0),atol=1e-6))
            self.assertEqual(float(batch.probs[i,len(m['actions']):].sum().detach()),0)
        loss=-batch.log_prob(torch.tensor([1,2,0])).mean()+values.square().mean()-0.01*batch.entropy().mean()
        loss.backward()
        self.assertTrue(all(p.grad is None or torch.isfinite(p.grad).all() for p in model.parameters()))

    def test_thermal_hysteresis_and_power_cap_removal(self):
        monitor=ResourceMonitor({'gpu_pause_temperature_c':78,'gpu_resume_temperature_c':72,'gpu_power_limit_w':320},ROOT)
        self.assertFalse(monitor.gpu_reasons(77,310,320))
        self.assertTrue(monitor.gpu_reasons(78,310,320))
        self.assertTrue(monitor.gpu_reasons(75,310,320))
        self.assertFalse(monitor.gpu_reasons(72,310,320))
        self.assertIn('GPU driver power cap missing or changed',monitor.gpu_reasons(40,40,360))

    def test_teacher_does_not_invent_preview_targets(self):
        self.assertIsNone(teacher_indices({'phase':'preview'}))
        self.assertEqual(teacher_indices({'phase':'move','baseline':[{'heuristic':1},{'heuristic':2},{'heuristic':2}]}),[1,2])

    def test_curated_spreads_legality_and_family_separation(self):
        corpus=json.loads((ROOT/'data/curated/corpus.json').read_text())
        for a,b in [('train','validation'),('train','test'),('validation','test')]:
            self.assertFalse(any(len(set(x['species'])&set(y['species']))>=5 for x in corpus[a] for y in corpus[b]))
        for split in ('train','validation','test'):
            self.assertTrue(all(t['original_export'].count('EVs:')==6 for t in corpus[split]))

    def test_structured_player_view_private_item_invariance(self):
        config=json.loads((ROOT/'configs/stage2.json').read_text())
        teams=json.loads((ROOT/'data/curated/corpus.json').read_text())['train']
        own,opponent=teams[0]['packed'],teams[1]['packed']
        fields=opponent.split(']')
        item_index=next(i for i,m in enumerate(fields) if not m.split('|')[2].endswith('ite'))
        parts=fields[item_index].split('|'); parts[2]=''; fields[item_index]='|'.join(parts)
        observed=[]
        # Published sets omit gender, so a different seed legitimately changes
        # visible genders. Hold that visible information fixed for this audit.
        for foe,seed in [(opponent,[1,2,3,4]),(']'.join(fields),[1,2,3,4])]:
            bridge=Bridge(config['node'],ROOT,ROOT/'artifacts/test-v2-private.log')
            try:
                bridge.send({'type':'start','teams':[own,foe],'seed':seed,'encoding':'structured-v2'})
                while True:
                    msg=bridge.receive()
                    if msg['seat']=='p1':
                        observed.append(msg); break
            finally:
                bridge.close()
        self.assertEqual(len(observed[0]['observation']),832)
        self.assertEqual(len(observed[0]['actions'][0]),256)
        self.assertEqual(observed[0]['observation'],observed[1]['observation'])
        self.assertEqual(observed[0]['actions'],observed[1]['actions'])


if __name__=='__main__': unittest.main()
