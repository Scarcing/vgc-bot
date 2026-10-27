"""Collect verified local stage-four implementation/pilot evidence without modifying weights."""
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import traceback

import torch

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from vgc_pipeline.model4 import Policy4
from vgc_pipeline.stage4 import packed3
from vgc_pipeline.storage import atomic_json


def main():
    torch.set_num_threads(2)
    run=ROOT/'artifacts/stage4-pilot';status=json.loads((run/'status.json').read_text())
    source_checks={}
    for name in ('stage3','stage4-pilot','stage4-training'):
        manifest=json.loads((ROOT/'artifacts'/name/'implementation.json').read_text())
        changed=[p for p,h in manifest['source_sha256'].items() if hashlib.sha256((ROOT/p).read_bytes()).hexdigest()!=h]
        assert not changed,changed
        source_checks[name]='All recorded source hashes unchanged'
    checkpoint=run/json.loads((run/'latest.json').read_text())['path'];saved=torch.load(checkpoint,map_location='cpu',weights_only=False)
    model=Policy4(saved['config']['model']).eval();model.load_state_dict(saved['policy'])
    fixtures=json.loads((ROOT/'research/stage4-feedback-fixtures.json').read_text());hidden=torch.zeros(1,model.hidden);scenarios={}
    with torch.inference_mode():
        for phase,msg in fixtures.items():
            obs,actions,mask,classes=packed3(torch,[msg],'cpu');dist,_,hidden=model.forward_batch(obs,actions,hidden,mask,classes)
            probs=dist.probs[0];top=int(probs.argmax())
            scenarios[phase]={'most_likely_order':msg['choices'][top],'probability':float(probs[top]),
                'voluntary_switch_probability':sum(float(probs[i]) for i,c in enumerate(msg['choices']) if 'switch ' in c) if phase=='move' else None}
    # Real GPU teaching check included preview CE; show the trained head changed.
    v=ROOT/'artifacts/stage4-verification'
    initial=torch.load(v/'checkpoint-00000000-00000000.pt',map_location='cpu',weights_only=False)
    last=torch.load(v/json.loads((v/'latest.json').read_text())['path'],map_location='cpu',weights_only=False)
    preview_delta=float((initial['policy']['preview_score.0.weight']-last['policy']['preview_score.0.weight']).norm())
    assert preview_delta>0
    league=ROOT/'artifacts/stage4-league-check'
    resumed=torch.load(league/json.loads((league/'latest.json').read_text())['path'],map_location='cpu',weights_only=False)
    assert resumed['games']==24 and resumed['league_scores']
    records=[json.loads(line) for line in (run/'metrics.jsonl').read_text().splitlines()]
    resources=[r['resources'] for r in records if r.get('resources')]
    report={'reviewed_at_unix':time.time(),'parameters':sum(p.numel() for p in model.parameters()),
        'pilot':{'state':status['state'],'aggregate_decisions':status['training_decisions'],'learner_requests':status['learner_decisions'],
            'games':status['training_games_completed'],'updates':status['optimizer_updates'],'validation_games':status['validation_games_completed'],
            'simulator_failures':status['simulator_failures'],'handled_unavailable_choices':status['unavailable_choices'],
            'session_seconds':status['session_seconds'],'phase_timings':status['phase_timings'],'latest_validation':status['last_evaluation']},
        'preview_teaching_gpu_weight_delta_norm':preview_delta,'public_fixture_diagnostics':scenarios,
        'fixture_limit':'MC451 is a training-corpus approximation to the public matchup, not the actual hidden live opponent set; diagnostic probabilities are not strength.',
        'observed_resource_samples':{'maximum_gpu_temperature_c':max(r.get('gpu_temperature_c',0) for r in resources),
            'maximum_gpu_power_w':max(r.get('gpu_power_w',0) for r in resources),
            'minimum_available_ram_gib':min(r.get('available_ram_gib',999) for r in resources)},
        'limits':status['guardrails'],'source_integrity':source_checks,
        'restart_and_league_check':{'games_after_restart':resumed['games'],'updates':resumed['updates'],'league_scores':resumed['league_scores']},
        'controls':json.loads((ROOT/'research/stage4-controls.json').read_text()),
        'tests':json.loads((ROOT/'research/stage4-checks.json').read_text()),
        'limitations':['Pilot is not stronger than stage three on current small development samples.',
            'Search supports only fresh first-turn roots and is offline, not connected to training/live inference.',
            'Search worlds and preview rollout labels are approximate; no optimal-action claim.',
            'Existing development validation is reused; no fresh final test or new ladder result.',
            'Long-duration training, a faithful accelerated simulator and fully general history reconstruction remain future work.'],
        'training_running':False,'continuation':'Prepared, not started; capped at 15 minutes per session; no external games'}
    atomic_json(ROOT/'research/stage4-review.json',report)
    print(json.dumps({k:report[k] for k in ('parameters','preview_teaching_gpu_weight_delta_norm','public_fixture_diagnostics','observed_resource_samples','restart_and_league_check','source_integrity')},indent=2),flush=True)


if __name__=='__main__':
    code=0
    try:main()
    except BaseException:traceback.print_exc();code=1
    sys.stdout.flush();sys.stderr.flush();os._exit(code)
