import json
from pathlib import Path
import sys
import unittest

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from vgc_pipeline.bridge import Bridge
from vgc_pipeline.stage3 import Stage3,WindowComplete
from types import SimpleNamespace
import time


class Stage3PrivacyTests(unittest.TestCase):
    def test_hidden_opponent_item_does_not_change_tactical_inputs(self):
        cfg=json.loads((ROOT/'configs/stage3.json').read_text());teams=json.loads((ROOT/'data/curated-stage3/corpus.json').read_text())['train']
        own,foe=teams[0]['packed'],teams[1]['packed'];fields=foe.split(']')
        i=next(i for i,m in enumerate(fields) if not m.split('|')[2].endswith('ite'))
        p=fields[i].split('|');p[2]='';fields[i]='|'.join(p);observed=[]
        for opponent in [foe,']'.join(fields)]:
            bridge=Bridge(cfg['node'],ROOT,ROOT/'artifacts/test-v3-private.log',script='tools/stage3_bridge.cjs')
            try:
                bridge.send({'type':'start','teams':[own,opponent],'seed':[1,2,3,4]})
                while True:
                    msg=bridge.receive()
                    if msg['seat']=='p1':observed.append(msg);break
            finally:bridge.close()
        for key in ['observation','actions','choices','tactical','action_classes','potential']:self.assertEqual(observed[0][key],observed[1][key])
        self.assertEqual(len(observed[0]['observation']),1152);self.assertEqual(len(observed[0]['actions'][0]),384)

    def test_training_window_is_a_hard_stop_for_new_work(self):
        with self.assertRaises(WindowComplete):Stage3.controls(SimpleNamespace(config={'window_end_unix':time.time()-1}))

    def test_new_holdouts_do_not_reuse_consumed_stage_two_families(self):
        new=json.loads((ROOT/'data/curated-stage3/corpus.json').read_text());old=json.loads((ROOT/'artifacts/stage2/corpus.json').read_text())
        prior=[t for split in ['train','validation','test'] for t in old[split]]
        for split in ['validation','test']:
            self.assertFalse(any(len(set(x['species'])&set(y['species']))>=5 for x in new[split] for y in prior))


if __name__=='__main__':unittest.main()
