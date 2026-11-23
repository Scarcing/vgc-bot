"""Prepare the authorized November 20--23 OTS/BO3 transfer without mutating baselines."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from vgc_pipeline.storage import atomic_json


def main():
    out=ROOT/'artifacts/stage6-20261120';profile=ROOT/'configs/stage6-20261120.json'
    if out.exists() or profile.exists():raise RuntimeError('Preparation is one-time; use existing controls to resume')
    digest=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
    source=ROOT/'artifacts/stage5-20261030/checkpoint-00845824-00158619.pt'
    expected='eafc2389dd6d372a0eb80392838ab76153a62518348de94fea73cf3b15dd201e'
    if digest(source)!=expected:raise RuntimeError('Stage-five baseline fingerprint changed')
    historical=json.loads((source.parent/'implementation.json').read_text())
    for name,value in historical['source_sha256'].items():
        if digest(ROOT/name)!=value:raise RuntimeError(f'Historical implementation changed: {name}')
    cfg=json.loads((ROOT/'configs/stage5-20261030.json').read_text())
    for key in ('window_end_unix','window_controller_sha256','maximum_session_seconds','preview_teacher','curriculum'):
        cfg.pop(key,None)
    cfg.update(schema=6,stage='stage6_ots_bo3_transfer',seed=61120,run_directory='artifacts/stage6-20261120',
        initial_checkpoint='artifacts/stage6-20261120/baseline-stage5-final.pt',initial_checkpoint_sha256=expected,
        ots_bo1_decisions=2000000,evaluation_sets=48,evaluation_every_decisions=250000,evaluation_seed=2026112006,
        parallel_battles=12,checkpoint_every_decisions=5000)
    cfg['model']['observation_dim']=3945
    cfg['training'].update(learning_rate=.00003,teacher_aux_coefficient=.003,opponent_mixture={'self':.5,'historical':.3,'baseline5':.2})
    cfg['resources']['league_keep']=16
    out.mkdir();shutil.copy2(source,out/'baseline-stage5-final.pt')
    if digest(out/'baseline-stage5-final.pt')!=expected:raise RuntimeError('Baseline copy verification failed')
    shutil.copy2(ROOT/cfg['corpus_path'],out/'corpus.json')
    atomic_json(profile,cfg)
    deadline=datetime.fromisoformat('2026-11-23T09:00:00+08:00')
    atomic_json(out/'window.json',{'pause_at_unix':deadline.timestamp(),'pause_at_hkt':deadline.isoformat(),
                                 'origin':'User authorization: train until 23 November 09:00 HKT, then pause'})
    atomic_json(out/'control.json',{'action':'pause','origin':'preflight'})
    corpus=json.loads((out/'corpus.json').read_text())
    atomic_json(out/'preparation.json',{'state':'prepared_not_started','baseline_sha256':expected,
        'pause_at_hkt':deadline.isoformat(),'corpus_counts':{k:len(corpus[k]) for k in ('train','validation','test')},
        'hardware_guardrails':cfg['resources'],'external_battles_enabled':False,
        'curriculum':'2m OTS BO1 aggregate decisions, then full BO3 sets; all parameters unfrozen',
        'reward':'Terminal game win/loss in BO1 phase, terminal set win/loss in BO3; no per-switch reward',
        'privacy':'Opponent public sheet whitelist; stats/spreads and current-game selected four hidden',
        'resume':'Policy, optimizer, counters and random state retained; deadline separate from immutable training config'})
    print(json.dumps({'prepared':str(out),'pause_at_hkt':deadline.isoformat(),'baseline_sha256':expected}))


if __name__=='__main__':main()
