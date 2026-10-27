"""Prepare the authorized Oct 24–26 run without altering the completed pilot/continuation."""
import copy
from datetime import datetime
import hashlib
import json
import os
from pathlib import Path
import shutil
import sys
import time
import traceback

import torch

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from vgc_pipeline.storage import atomic_json
from tools.prepare_stage4_continuation import equal


def main():
    source=ROOT/'artifacts/stage4-training';destination=ROOT/'artifacts/stage4-window-20261024'
    config_path=ROOT/'configs/stage4-window-20261024.json'
    assert not destination.exists() and not config_path.exists(),'Never overwrite an existing run'
    manifest=json.loads((source/'implementation.json').read_text())
    for name,digest in manifest['source_sha256'].items():
        assert hashlib.sha256((ROOT/name).read_bytes()).hexdigest()==digest,name
    checkpoint=source/json.loads((source/'latest.json').read_text())['path']
    source_hash=hashlib.sha256(checkpoint.read_bytes()).hexdigest()
    saved=torch.load(checkpoint,map_location='cpu',weights_only=False);old=copy.deepcopy(saved['config']);new=copy.deepcopy(old)
    assert saved['encoding']=='cts-v4-typed12x160-preview84-candidate-gate-v1'
    assert manifest['config_hash']==saved['config_hash']==hashlib.sha256(json.dumps(old,sort_keys=True).encode()).hexdigest()
    deadline=int(datetime.fromisoformat('2026-10-26T06:00:00+08:00').timestamp())
    assert time.time()<deadline<time.time()+172800
    new.update(run_directory=str(destination.relative_to(ROOT)).replace('\\','/'),pilot_training_decisions=100000000,
        maximum_session_seconds=172800,window_end_unix=deadline,parallel_battles=16,
        evaluation_every_decisions=100000,evaluation_games=160,evaluation_seed=202610244,maximum_restarts=8,
        window_controller_sha256=hashlib.sha256((ROOT/'vgc_pipeline/stage4_window_supervisor.py').read_bytes()).hexdigest())
    new['training']['minibatch_sequences']=32
    assert new['resources']==old['resources'],'Hardware guardrails must be unchanged'
    assert new['model']==old['model'],'This run continues the same model'
    new_hash=hashlib.sha256(json.dumps(new,sort_keys=True).encode()).hexdigest()
    migrated=copy.deepcopy(saved);migrated['config']=new;migrated['config_hash']=new_hash
    destination.mkdir();target=destination/checkpoint.name;torch.save(migrated,target)
    checked=torch.load(target,map_location='cpu',weights_only=False);original=copy.deepcopy(saved)
    for d in (checked,original):d.pop('config');d.pop('config_hash')
    equal(checked,original)
    assert hashlib.sha256(checkpoint.read_bytes()).hexdigest()==source_hash
    shutil.copy2(source/'corpus.json',destination/'corpus.json')
    for league in source.glob('league-*.pt'):shutil.copy2(league,destination/league.name)
    manifest['config_hash']=new_hash
    atomic_json(destination/'implementation.json',manifest);atomic_json(destination/'latest.json',{'path':target.name});atomic_json(config_path,new)
    report={'state':'prepared_not_started','authorization':'Continuous local training until 26 October 2026 06:00 GMT+8',
        'window_end_unix':deadline,'source_checkpoint':str(checkpoint),'source_sha256':source_hash,
        'destination_checkpoint':str(target),'decisions':saved['decisions'],'optimizer_updates':saved['updates'],
        'all_non_config_checkpoint_state_exactly_equal':True,'source_files_unchanged':True,'hardware_limits_unchanged':True,
        'changed_config_keys':[k for k in new if new[k]!=old.get(k)],
        'note':'More parallel rollouts and a larger minibatch; periodic development evaluation every 100k requests. The existing learning-rate schedule uses the larger secondary decision ceiling. No warmup reset or preview-only candidate promotion.',
        'start_command':'.\\stage4.ps1 start -Config configs/stage4-window-20261024.json'}
    atomic_json(destination/'preparation.json',report);print(json.dumps(report,indent=2),flush=True)


if __name__=='__main__':
    code=0
    try:main()
    except BaseException:traceback.print_exc();code=1
    sys.stdout.flush();sys.stderr.flush();os._exit(code)
