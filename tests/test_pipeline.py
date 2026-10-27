import json
from pathlib import Path
import sys
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from vgc_pipeline.bridge import Bridge


class IntegrationTests(unittest.TestCase):
    def test_opponent_private_item_and_rng_do_not_change_preview(self):
        cfg = json.loads((ROOT / 'configs/pipeline.json').read_text())
        corpus = json.loads((ROOT / 'artifacts/pipeline/corpus.json').read_text())
        own = corpus['train'][0]['packed']
        opponent = corpus['train'][1]['packed']
        # Reorder held items across opponent slots; all are non-duplicated and ordinary
        # legality is checked by the simulator, so use a guaranteed valid empty item edit.
        fields = opponent.split(']')
        ordinary = next(i for i, member in enumerate(fields) if not member.split('|')[2].endswith('ite'))
        first = fields[ordinary].split('|')
        first[2] = ''
        fields[ordinary] = '|'.join(first)
        changed = ']'.join(fields)
        previews = []
        for team, seed in [(opponent,[1,2,3,4]), (changed,[5,6,7,8])]:
            time.sleep(1.1)  # Ensure wall-clock timestamps differ between simulator starts.
            b = Bridge(cfg['node'], ROOT, ROOT/'artifacts/test-private-view.log')
            try:
                b.send({'type':'start','teams':[own,team],'seed':seed,'audit':True})
                while True:
                    msg = b.receive()
                    if msg['seat'] == 'p1':
                        previews.append(msg)
                        break
            finally: b.close()
        (ROOT/'artifacts/private-view-audit.json').write_text(json.dumps([m['evidence'] for m in previews],indent=2))
        self.assertEqual(previews[0]['observation'],previews[1]['observation'])
        self.assertEqual(previews[0]['actions'],previews[1]['actions'])
        self.assertEqual(previews[0]['choices'],previews[1]['choices'])

    def test_gpu_policy_forward_backward_changes_weights(self):
        import torch
        from vgc_pipeline.model import Policy
        cfg = json.loads((ROOT/'configs/pipeline.json').read_text())['model']
        torch.set_num_threads(2)
        model=Policy(cfg).cuda()
        optimizer=torch.optim.Adam(model.parameters(),lr=0.001)
        before=model.score[-1].weight.detach().clone()
        hidden=torch.zeros(1,cfg['hidden'],device='cuda')
        dist,value,hidden=model(torch.randn(1,cfg['observation_dim'],device='cuda'),torch.randn(12,cfg['action_dim'],device='cuda'),hidden)
        loss=-dist.log_prob(torch.tensor(2,device='cuda'))+(value-1).square()
        optimizer.zero_grad()
        loss.backward()
        self.assertTrue(all(p.grad is None or torch.isfinite(p.grad).all() for p in model.parameters()))
        optimizer.step()
        self.assertFalse(torch.equal(before,model.score[-1].weight))


if __name__ == '__main__': unittest.main()
