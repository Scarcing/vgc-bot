"""CPU inference/privacy checks only: no optimizer or training updates are created."""
import copy
import json
import os
from pathlib import Path
import sys
import unittest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import torch
from vgc_pipeline.bridge import Bridge
from vgc_pipeline.model5 import Policy5
from vgc_pipeline.model6 import Policy6
from vgc_pipeline.stage5 import packed3

ROOT=Path(__file__).resolve().parents[1]


class MDInputs(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        torch.set_num_threads(2)
        cls.corpus=json.loads((ROOT/'data/md-v1/corpus.json').read_text())
        cls.teams=[t for t in cls.corpus['train'] if t['origin']=='md_library']
        cls.config={m:json.loads((ROOT/f'configs/md-v1-{m}.json').read_text()) for m in ('cts','ots')}

    def preview(self,mode,foe):
        bridge=Bridge(self.config[mode]['node'],ROOT,ROOT/f'artifacts/test-md-v1-{mode}.log',script=f'tools/md_v1_{mode}_bridge.cjs')
        try:
            bridge.send({'type':'start','teams':[self.teams[0]['packed'],foe],'seed':[1,2,3,4],'baseline_seats':[]})
            while True:
                msg=bridge.receive()
                if msg.get('seat')=='p1':return msg
        finally:bridge.close()

    def test_cts_never_receives_private_enemy_sheet(self):
        foe=self.teams[1]['packed'];mons=foe.split(']');fields=mons[0].split('|')
        fields[2]='';fields[5]='Docile';fields[6]='0,0,0,0,0,0';mons[0]='|'.join(fields)
        original=self.preview('cts',foe);changed=self.preview('cts',']'.join(mons))
        self.assertEqual(len(original['observation']),3241)
        self.assertEqual(original['observation'],changed['observation'])
        self.assertEqual(original['actions'],changed['actions'])

    def test_ots_receives_sheet_but_not_exact_enemy_stats(self):
        foe=self.teams[1]['packed'];mons=foe.split(']');fields=mons[0].split('|')
        fields[5]='Docile';fields[6]='0,0,0,0,0,0';mons[0]='|'.join(fields)
        original=self.preview('ots',foe);changed=self.preview('ots',']'.join(mons))
        self.assertEqual(len(original['observation']),3945)
        self.assertEqual(original['observation'],changed['observation'])
        fields[2]='';mons[0]='|'.join(fields)
        self.assertNotEqual(original['observation'],self.preview('ots',']'.join(mons))['observation'])

    def test_matching_mc_checkpoint_loads_and_infers_for_each_version(self):
        for mode,constructor in [('cts',Policy5),('ots',Policy6)]:
            cfg=self.config[mode];model=constructor(cfg['model']).eval();model.requires_grad_(False)
            saved=torch.load(ROOT/cfg['initial_checkpoint'],map_location='cpu',weights_only=False)
            model.load_state_dict(saved['policy'],strict=True)
            msg=self.preview(mode,self.teams[1]['packed']);obs,actions,mask,classes=packed3(torch,[msg],'cpu')
            with torch.inference_mode():dist,value,state=model.forward_batch(obs,actions,torch.zeros(1,model.hidden),mask,classes)
            self.assertTrue(torch.isfinite(dist.probs).all());self.assertTrue(torch.isfinite(value).all())
            self.assertEqual(state.shape,(1,192));self.assertAlmostEqual(float(dist.probs.sum()),1.,places=5)

    def test_commander_request_enumeration_in_both_information_modes(self):
        dozo=next(t for t in self.teams if 'Dondozo' in t['species'] and 'Tatsugiri' in t['species'])
        for mode in ('cts','ots'):
            worker=Bridge(self.config[mode]['node'],ROOT,ROOT/f'artifacts/test-md-v1-commander-{mode}.log',script=f'tools/md_v1_{mode}_bridge.cjs')
            try:
                worker.send({'type':'start','teams':[dozo['packed'],self.teams[0]['packed']],'seed':[1,2,3,4],'baseline_seats':[],'audit':True})
                saw_move=False
                for _ in range(8):
                    msg=worker.receive()
                    if msg['type']!='request':continue
                    index=0
                    if msg['seat']=='p1' and msg['phase']=='preview':
                        mons=msg['evidence']['request']['side']['pokemon']
                        leads=[next(i+1 for i,m in enumerate(mons) if m['details'].split(',')[0].startswith(species)) for species in ('Dondozo','Tatsugiri')]
                        back=[i for i in range(1,7) if i not in leads][:2]
                        index=msg['choices'].index('team '+''.join(map(str,leads+back)))
                    if msg['seat']=='p1' and msg['phase']=='move':
                        self.assertTrue(all(', pass' in c for c in msg['choices']))
                        self.assertEqual(len(msg['observation']),self.config[mode]['model']['observation_dim'])
                        saw_move=True;break
                    worker.send({'type':'choose','seat':msg['seat'],'id':msg['id'],'index':index})
                self.assertTrue(saw_move)
            finally:worker.close()

    def test_both_versions_remain_paused_and_untrained(self):
        for mode,cfg in self.config.items():
            out=ROOT/cfg['run_directory'];control=json.loads((out/'control.json').read_text());status=json.loads((out/'status.json').read_text())
            self.assertEqual(control['action'],'pause');self.assertEqual(status['optimizer_updates'],0)
            self.assertEqual(status['training_decisions'],0);self.assertFalse((out/'latest.json').exists())
        self.assertEqual(self.config['cts']['battle_mode'],'bo1');self.assertEqual(self.config['ots']['battle_mode'],'bo3')


if __name__=='__main__':
    result=unittest.TextTestRunner(verbosity=2).run(unittest.defaultTestLoader.loadTestsFromTestCase(MDInputs))
    sys.stdout.flush();sys.stderr.flush();os._exit(0 if result.wasSuccessful() else 1)
