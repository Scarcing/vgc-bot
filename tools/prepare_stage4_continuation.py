"""Prepare, but do not start, a separate bounded continuation with exact optimizer/RNG state."""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import traceback

import torch

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from vgc_pipeline.storage import atomic_json


def equal(a,b):
    assert type(a) is type(b)
    if isinstance(a,torch.Tensor):assert torch.equal(a,b)
    elif isinstance(a,dict):
        assert a.keys()==b.keys()
        for k in a:equal(a[k],b[k])
    elif isinstance(a,(list,tuple)):
        assert len(a)==len(b)
        for x,y in zip(a,b):equal(x,y)
    else:assert a==b


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--decisions',type=int,default=500000);p.add_argument('--seconds',type=int,default=900);a=p.parse_args()
    if not 1<=a.seconds<=900:raise ValueError('This preparation tool keeps the 15-minute session cap')
    source=ROOT/'artifacts/stage4-pilot';destination=ROOT/'artifacts/stage4-training';config_path=ROOT/'configs/stage4-continuation.json'
    assert not destination.exists() and not config_path.exists(),'Never overwrite an earlier run'
    status=json.loads((source/'status.json').read_text());assert status['state']=='stage_complete'
    manifest=json.loads((source/'implementation.json').read_text())
    for name,digest in manifest['source_sha256'].items():assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==digest,name
    checkpoint=source/json.loads((source/'latest.json').read_text())['path'];saved=torch.load(checkpoint,map_location='cpu',weights_only=False)
    assert a.decisions>saved['decisions']
    old=copy.deepcopy(saved['config']);new=copy.deepcopy(old)
    new.update(run_directory=str(destination.relative_to(ROOT)).replace('\\','/'),pilot_training_decisions=a.decisions,maximum_session_seconds=a.seconds)
    new_hash=hashlib.sha256(json.dumps(new,sort_keys=True).encode()).hexdigest()
    migrated=copy.deepcopy(saved);migrated['config']=new;migrated['config_hash']=new_hash
    destination.mkdir()
    target=destination/checkpoint.name;torch.save(migrated,target)
    checked=torch.load(target,map_location='cpu',weights_only=False)
    original=copy.deepcopy(saved)
    for d in (checked,original):d.pop('config');d.pop('config_hash')
    equal(checked,original)
    shutil.copy2(source/'corpus.json',destination/'corpus.json')
    for league in source.glob('league-*.pt'):shutil.copy2(league,destination/league.name)
    manifest['config_hash']=new_hash
    atomic_json(destination/'implementation.json',manifest);atomic_json(destination/'latest.json',{'path':target.name});atomic_json(config_path,new)
    report={'state':'prepared_not_started','source_checkpoint':str(checkpoint),'source_sha256':hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
        'destination_checkpoint':str(target),'all_non_config_checkpoint_state_exactly_equal':True,'source_files_unchanged':True,
        'changed_config_keys':['run_directory','pilot_training_decisions','maximum_session_seconds'],
        'note':'Learning rate will reschedule against the larger decision cap; hardware limits and finite session cap are preserved.',
        'start_command':'.\\stage4.ps1 start -Config configs/stage4-continuation.json'}
    atomic_json(destination/'preparation.json',report);print(json.dumps(report,indent=2),flush=True)


if __name__=='__main__':
    code=0
    try:main()
    except BaseException:traceback.print_exc();code=1
    sys.stdout.flush();sys.stderr.flush();os._exit(code)
