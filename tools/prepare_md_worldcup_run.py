"""Prepare the explicitly authorized CTS continuation through Dec 10 09:00 HKT."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import random
import shutil
import sys
import time
ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from vgc_pipeline.storage import atomic_json

def main():
    output=ROOT/'artifacts/md-v1-cts-worldcup-20261209';profile=ROOT/'configs/md-v1-cts-worldcup-20261209.json'
    refresh='--refresh-prepared' in sys.argv
    if output.exists() or profile.exists():
        if not refresh or (output/'latest.json').exists() or json.loads((output/'control.json').read_text())['action']!='pause':
            raise RuntimeError('Preserve an existing continuation run; only a paused untrained preparation may refresh')
    previous=ROOT/'artifacts/md-v1-cts-20261208';latest=json.loads((previous/'latest.json').read_text())
    source=previous/latest['path'];digest=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
    history=json.loads((previous/'implementation.json').read_text())
    for name,expected in history['source_sha256'].items():
        if digest(ROOT/name)!=expected:raise RuntimeError('Historical implementation changed: '+name)
    status=json.loads((previous/'status.json').read_text())
    if status['state']!='paused_deadline':raise RuntimeError('Previous CTS run must remain paused')
    corpus=json.loads((ROOT/'data/md-v1-worldcup-20261209/corpus.json').read_text())
    cfg=json.loads((ROOT/'configs/md-v1-cts.json').read_text())
    cfg.update(stage='M-D v1-cts World Cup continuation',run_directory='artifacts/md-v1-cts-worldcup-20261209',
        corpus_path='data/md-v1-worldcup-20261209/corpus.json',initial_checkpoint='artifacts/md-v1-cts-worldcup-20261209/baseline-before-worldcup.pt',
        initial_checkpoint_sha256=digest(source),seed=2026120901,pilot_training_decisions=200000000,
        trainer_module='vgc_pipeline.md_v1_worldcup',supervisor_module='vgc_pipeline.md_v1_worldcup_supervisor',
        validation_schedule='data/md-v1-worldcup-20261209/validation-schedule.json',evaluation_seed=2026120903,
        evaluation_sets=160,evaluation_every_decisions=250000,training_team_mix=corpus['training_sampling'],
        lineage={'source':str(source.relative_to(ROOT)).replace('\\','/'),'sha256':digest(source),
                 'decisions':status['training_decisions'],'learner_decisions':status['learner_decisions'],
                 'games':status['training_games_completed'],'updates':status['optimizer_updates']},
        dataset_revision='world-cup-20261209')
    # The evaluation schedule is created completely before any rollout can consume
    # random numbers, and stays identical across checkpoint evaluations.
    rng=random.Random(cfg['evaluation_seed']);teams=list(corpus['validation']);rng.shuffle(teams);fixtures=[]
    for i,a in enumerate(teams):
        b=teams[(i+17)%len(teams)];seeds=[[rng.randrange(65536) for _ in range(4)] for _ in range(5)]
        for order,seat in [([a,b],'p1'),([b,a],'p2'),([b,a],'p1'),([a,b],'p2')]:
            fixtures.append({'teams':[x['id'] for x in order],'seat':seat,'game_seeds':seeds})
    atomic_json(ROOT/cfg['validation_schedule'],{'split':'validation','seed':cfg['evaluation_seed'],'fixtures':fixtures,
        'design':'40 pair fixtures, four balanced team/seat legs per pair; no final-test teams'})
    output.mkdir(exist_ok=True)
    if (output/'baseline-before-worldcup.pt').exists():
        if digest(output/'baseline-before-worldcup.pt')!=digest(source):raise RuntimeError('Prepared source checkpoint changed')
    else:shutil.copy2(source,output/'baseline-before-worldcup.pt')
    shutil.copy2(ROOT/cfg['corpus_path'],output/'corpus.json')
    atomic_json(profile,cfg)
    deadline=datetime.fromisoformat('2026-12-10T09:00:00+08:00')
    atomic_json(output/'window.json',{'pause_at_unix':deadline.timestamp(),'pause_at_hkt':deadline.isoformat(),
        'origin':'User: train with the recommended World Cup split until December 10 09:00 HKT, then pause'})
    atomic_json(output/'control.json',{'action':'pause','origin':'awaiting_launch_verification','requested_at':time.time()})
    atomic_json(output/'preparation.json',{'state':'prepared_paused','stage':cfg['stage'],'checkpoint':cfg['lineage'],
        'world_cup_split':{'train':291,'validation':40,'test':80},'total_training_teams':446,
        'training_mix':cfg['training_team_mix'],'old_holdouts_retired_for_new_claims':True,
        'optimizer_continuation':True,'final_test_used_for_training':False,'pause_at_hkt':deadline.isoformat()})
    atomic_json(output/'status.json',{'state':'prepared_paused','updated_at_unix':time.time(),'stage':cfg['stage'],
        'training_decisions':0,'optimizer_updates':0,'reason':'Prepared new split; awaiting launch checks'})
    print(json.dumps({'profile':str(profile),'lineage':cfg['lineage'],'validation_games_per_check':len(fixtures),'pause_at_hkt':deadline.isoformat()}))

if __name__=='__main__':main()
