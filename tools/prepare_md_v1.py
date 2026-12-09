"""Prepare separate M-D v1 CTS/OTS profiles in an explicitly paused state."""
import hashlib
import json
from pathlib import Path
import shutil
import sys
import time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from vgc_pipeline.storage import atomic_json


def main():
    digest=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
    corpus=json.loads((ROOT/'data/md-v1/corpus.json').read_text())
    previous=json.loads((ROOT/'configs/stage6-20261120.json').read_text())
    choices={'cts':ROOT/'artifacts/stage5-20261030/checkpoint-00845824-00158619.pt',
             'ots':ROOT/'artifacts/stage6-20261120'/json.loads((ROOT/'artifacts/stage6-20261120/latest.json').read_text())['path']}
    for mode,source in choices.items():
        output=ROOT/f'artifacts/md-v1-{mode}-20261208';config_path=ROOT/f'configs/md-v1-{mode}.json'
        if output.exists() or config_path.exists():raise RuntimeError(f'Preserve prepared {mode} run; do not overwrite')
        historical=json.loads((source.parent/'implementation.json').read_text())
        for name,expected in historical['source_sha256'].items():
            if digest(ROOT/name)!=expected:raise RuntimeError('Historical fingerprint changed: '+name)
        config=json.loads(json.dumps(previous))
        config.update(schema=7,stage='M-D v1-'+mode,mode=mode,battle_mode='bo1' if mode=='cts' else 'bo3',
            encoding='md-v1-'+mode+'-transfer-'+('typed3241' if mode=='cts' else 'sheet3945')+'-v1',
            format=corpus['format'],seed=2026120801 if mode=='cts' else 2026120802,
            run_directory=str(output.relative_to(ROOT)).replace('\\','/'),corpus_path='data/md-v1/corpus.json',
            simulator_directory='vendor/pokemon-showdown-md-v1',simulator_commit=corpus['simulator_commit'],
            initial_checkpoint=str((output/'baseline-mc.pt').relative_to(ROOT)).replace('\\','/'),initial_checkpoint_sha256=digest(source),
            pilot_training_decisions=1000000,parallel_battles=8,evaluation_sets=48,evaluation_every_decisions=100000,
            evaluation_seed=2026120803,ots_bo1_decisions=0,external_battles_enabled=False,
            requires_explicit_resume=True,training_order='cts_first',source_mode='cts_bo1' if mode=='cts' else 'ots_bo3')
        config['model']['observation_dim']=3241 if mode=='cts' else 3945
        config['training'].update(learning_rate=.00002,teacher_aux_coefficient=0.,opponent_mixture={'self':.5,'historical':.3,'baseline_mc':.2})
        config['resources']['league_keep']=8
        output.mkdir();shutil.copy2(source,output/'baseline-mc.pt');shutil.copy2(ROOT/'data/md-v1/corpus.json',output/'corpus.json')
        if digest(output/'baseline-mc.pt')!=digest(source):raise RuntimeError('Checkpoint copy mismatch')
        atomic_json(config_path,config)
        atomic_json(output/'control.json',{'action':'pause','origin':'user_wait_to_train','requested_at':time.time()})
        atomic_json(output/'window.json',{'pause_at_unix':0,'pause_at_hkt':None,'origin':'Awaiting explicit user instruction to resume; CTS first'})
        payload={'state':'prepared_paused','stage':config['stage'],'mode':mode,'battle_mode':config['battle_mode'],
            'updated_at_unix':time.time(),'reason':'User requested no training until instructed; CTS first',
            'training_decisions':0,'optimizer_updates':0,'initial_checkpoint':str(source),'initial_checkpoint_sha256':digest(source),
            'corpus_counts':{k:len(corpus[k]) for k in ('train','validation','test')},
            'training_sampling':corpus['training_sampling'],'resources':config['resources'],'external_battles_enabled':False,
            'inherited_knowledge':'Warm-start all matching M-C policy parameters; new optimizer when authorized',
            'purpose':'Feasibility experiment, not a ladder-strength claim'}
        atomic_json(output/'preparation.json',payload);atomic_json(output/'status.json',payload)
        print(json.dumps({'profile':str(config_path),'state':'prepared_paused','battle_mode':config['battle_mode'],'source':source.name}))

if __name__=='__main__':main()
