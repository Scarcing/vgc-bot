"""Freeze three checkpoints for comparison without changing any training run."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import sys
import time

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from vgc_pipeline.storage import atomic_json


def main():
    source=ROOT/'artifacts/stage5-20261030';out=ROOT/'artifacts/compare5-20261104';config=ROOT/'configs/compare5-20261104.json'
    if out.exists() or config.exists():raise RuntimeError('Keep existing evidence; this preparation is one-time')
    sha=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
    old=json.loads((source/'implementation.json').read_text())
    for name,value in old['source_sha256'].items():
        if sha(ROOT/name)!=value:raise RuntimeError('Historical implementation changed: '+name)
    cfg=json.loads((ROOT/'configs/stage5-20261030.json').read_text())
    pause_at=int(datetime.fromisoformat('2026-11-05T08:30:00+08:00').timestamp())
    assert time.time()<pause_at,'Authorized start time has passed'
    out.mkdir();(out/'models').mkdir()
    entries={
        'stage5_final':(source/json.loads((source/'latest.json').read_text())['path'],'stage5'),
        'stage5_best':(source/'champion.pt','stage5'),
        'stage4_baseline':(source/'baseline-stage4.pt','stage4')}
    models={}
    for label,(path,encoding) in entries.items():
        target=out/'models'/f'{label}.pt';shutil.copy2(path,target);fingerprint=sha(path)
        assert sha(target)==fingerprint;target.chmod(0o444)
        models[label]={'path':str(target.relative_to(ROOT)).replace('\\','/'),'source':str(path.relative_to(ROOT)).replace('\\','/'),
            'sha256':fingerprint,'encoding':encoding}
    corpus=ROOT/cfg['corpus_path'];target=out/'corpus.json';shutil.copy2(corpus,target)
    sources=dict(old['source_sha256'])
    sources.update({p:sha(ROOT/p) for p in ['vgc_pipeline/compare5.py','vgc_pipeline/compare5_supervisor.py']})
    new={'schema':1,'run_directory':str(out.relative_to(ROOT)).replace('\\','/'),'pause_at_unix':pause_at,
        'scheduled_pause_hkt':'2026-11-05T08:30:00+08:00','seed':20261104,'parallel_games':12,'max_requests_per_game':1000,
        'maximum_restarts':12,'models':models,'resources':cfg['resources'],'node':cfg['node'],'split':'test',
        'corpus_path':str(target.relative_to(ROOT)).replace('\\','/'),'corpus_sha256':sha(target),'source_sha256':sources}
    atomic_json(config,new);atomic_json(out/'control.json',{'action':'run','origin':'authorized_start','requested_at':time.time()})
    atomic_json(out/'preparation.json',{'state':'prepared','models':models,'pause_at_unix':pause_at,
        'no_training_started':True,'all_checkpoint_copies_identical':True,'historical_source_fingerprints_verified':True,
        'design':'38 held-out test teams; three model pairings; four seat/team-assignment legs per fixture'})
    print(json.dumps({'run_directory':new['run_directory'],'pause_hkt':new['scheduled_pause_hkt'],'models':models},indent=2))


if __name__=='__main__':main()
