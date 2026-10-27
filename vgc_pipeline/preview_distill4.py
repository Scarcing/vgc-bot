"""Conservative preview-head-only fit to exploratory paired-rollout labels; never promotes weights."""
import argparse
import copy
import hashlib
import json
import os
from pathlib import Path
import sys
import traceback

import torch
from .model4 import Policy4
from .stage4 import packed3
from .storage import atomic_json,replace_with_retry

ROOT=Path(__file__).resolve().parents[1]


def run(lab_path,fixture_path,out):
    if out.exists():raise RuntimeError('Preserve previous fits; choose a new output directory')
    out.mkdir(parents=True)
    lab=json.loads(lab_path.read_text());fixture=json.loads(fixture_path.read_text())['preview']
    checkpoint=ROOT/lab['checkpoint'];digest=hashlib.sha256(checkpoint.read_bytes()).hexdigest()
    torch.set_num_threads(2)
    saved=torch.load(checkpoint,map_location='cpu',weights_only=False)
    own=[p['details'].split(',')[0] for p in fixture['evidence']['request']['side']['pokemon']]
    if own!=lab['own_species']:raise ValueError('Preview candidate index mapping differs from the rollout experiment')
    model=Policy4(saved['config']['model']).eval();model.load_state_dict(saved['policy'])
    # Only the preview head may change. Battle scorer, gate, memory and value stay exact.
    model.requires_grad_(False);model.preview_score.requires_grad_(True)
    optimizer=torch.optim.Adam(model.preview_score.parameters(),lr=1e-4)
    obs,actions,mask,classes=packed3(torch,[fixture],'cpu');hidden=torch.zeros(1,model.hidden)
    indices=torch.tensor([fixture['choices'].index(r['order']) for r in lab['rankings']])
    scores=torch.tensor([(r['wins']+.5*r['draws']+1)/(r['games']+2) for r in lab['rankings']])
    target=torch.softmax(scores/.25,0)
    with torch.no_grad():reference=model.forward_batch(obs,actions,hidden,mask,classes)[0].probs.detach()
    initial=copy.deepcopy(model.state_dict());losses=[];accepted_steps=0
    for _ in range(20):
        previous=copy.deepcopy(model.state_dict())
        dist,_,_=model.forward_batch(obs,actions,hidden,mask,classes)
        # Fit only alternatives actually tested; do not label the other 165 leads as wrong.
        conditional=torch.log_softmax(dist.logits[0,indices],0)
        kl=(reference*(reference.clamp_min(1e-12).log()-dist.logits)).sum()
        confidence=lab['paired_seeds']/(lab['paired_seeds']+16)
        loss=-confidence*(target*conditional).sum()+.5*kl
        if not torch.isfinite(loss):raise FloatingPointError('Nonfinite preview fit')
        optimizer.zero_grad();loss.backward();torch.nn.utils.clip_grad_norm_(model.preview_score.parameters(),.5);optimizer.step()
        with torch.no_grad():
            new=model.forward_batch(obs,actions,hidden,mask,classes)[0]
            measured=float((reference*(reference.clamp_min(1e-12).log()-new.logits)).sum())
        if measured>.01:model.load_state_dict(previous);break
        accepted_steps+=1;losses.append(float(loss.detach()))
    for name,value in model.state_dict().items():
        if not name.startswith('preview_score.'):assert torch.equal(value,initial[name]),name
    changed=any(not torch.equal(v,initial[k]) for k,v in model.state_dict().items() if k.startswith('preview_score.'))
    assert hashlib.sha256(checkpoint.read_bytes()).hexdigest()==digest
    metadata={'base_checkpoint':str(checkpoint),'base_checkpoint_sha256':digest,'lab':str(lab_path),'optimizer_steps':accepted_steps,
        'preview_head_changed':changed,'all_other_parameters_exactly_unchanged':True,'reference_kl_cap':.01,
        'losses':losses,'status':'Unpromoted development candidate; exploratory novice-rollout supervision; independent evaluation required'}
    target_path=out/'policy.pt';temporary=out/'policy.pt.tmp'
    torch.save({'encoding':saved['encoding'],'config':saved['config'],'policy':model.state_dict(),'decisions':saved['decisions'],'preview_fit':metadata},temporary)
    replace_with_retry(temporary,target_path);atomic_json(out/'report.json',metadata)
    return metadata


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--lab',type=Path,default=ROOT/'artifacts/stage4-preview-lab/report.json');p.add_argument('--fixture',type=Path,default=ROOT/'research/stage4-feedback-fixtures.json');p.add_argument('--out',type=Path,default=ROOT/'artifacts/stage4-preview-fit');a=p.parse_args()
    code=0
    try:print(json.dumps(run(a.lab,a.fixture,a.out),indent=2),flush=True)
    except BaseException:traceback.print_exc();code=1
    # This Python 3.15 / Torch installation also intermittently faults during
    # CPU interpreter teardown. All saved outputs and verifications precede exit.
    sys.stdout.flush();sys.stderr.flush();os._exit(code)
