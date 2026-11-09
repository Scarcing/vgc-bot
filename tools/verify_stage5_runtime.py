"""Bounded CPU integration: real simulator, immutable baseline, preview outcomes and PPO.

CPU mode makes this independent of the pending administrator GPU power-cap change.
It is a verification run; the durable training runner uses CUDA and all guardrails.
"""
import copy
import hashlib
import json
import os
from pathlib import Path
import random
import sys
import time
from types import SimpleNamespace
import traceback

import psutil
import torch

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from vgc_pipeline import __main__ as base
from vgc_pipeline.stage5 import Stage5
from vgc_pipeline.model5 import Policy5,migrate_stage4
from vgc_pipeline.model4 import Policy4
from vgc_pipeline.resources import apply_limits
from vgc_pipeline.storage import atomic_json


def main():
    cfg=json.loads((ROOT/'configs/stage5-20261030.json').read_text())
    out=ROOT/'artifacts/stage5-cpu-integration'
    if out.exists():raise RuntimeError('Preserve integration evidence; choose a new verification directory')
    out.mkdir();base.RUN=out
    cfg['parallel_battles']=8;cfg['training']['minibatch_sequences']=8;cfg['training']['ppo_epochs']=1
    cfg['training']['sequence_length']=8;cfg['training']['burn_in']=2
    job=apply_limits(cfg['resources']);torch.set_num_threads(4);torch.manual_seed(151030)
    saved=torch.load(ROOT/cfg['initial_checkpoint'],map_location='cpu',weights_only=False)
    x=Stage5.__new__(Stage5);x.config=cfg;x.torch=torch;x.device='cpu';x.workers=[]
    x.policy=Policy5(cfg['model']);migrate_stage4(x.policy,saved['policy'])
    x.mentor=Policy4(saved['config']['model']);x.mentor.load_state_dict(saved['policy']);x.mentor.eval();x.mentor.requires_grad_(False)
    x.frozen=copy.deepcopy(x.policy).eval();x.optimizer=torch.optim.Adam(x.policy.parameters(),lr=.00008)
    x.rng=random.Random(51030);x.decisions=0;x.learner_decisions=0;x.updates=0;x.supervised_updates=0
    x.curriculum_counts={};x.preview_data=[];x.preview_updates=0;x.preview_teacher_games=0;x.preview_generation=0;x.last_preview_refresh=0;x.last_choice=None
    x.statistics={k:0 for k in ['move_requests','hard_switch_orders','pivot_move_orders','switch_opportunities','switch_opportunities_taken']}
    x.unavailable_choices=0;x.duty=SimpleNamespace(finish=lambda *_:None)
    x.corpus=json.loads((ROOT/cfg['corpus_path']).read_text());began=time.monotonic()
    def status(phase,**_):
        atomic_json(out/'status.json',{'state':phase,'updated_at_unix':time.time(),'pid':os.getpid(),
            'decisions':x.decisions,'updates':x.updates,'preview_teacher_games':x.preview_teacher_games})
    def controls(phase='training'):
        if time.monotonic()-began>600:raise TimeoutError('Ten-minute CPU verification ceiling')
        if psutil.virtual_memory().available/1024**3<4:raise MemoryError('CPU verification RAM reserve')
        status(phase)
    x.status=status;x.controls=controls;x.metric=lambda row:None
    try:
        x.start_workers()
        x.refresh_preview_teacher();x.train_preview_teacher()
        before=x.policy.beliefs.weight.detach().clone()
        states=x.rollout(['baseline4','tactical','self','historical','baseline4','self','tactical','self'],x.corpus['train'])
        x.update_batch(states);x.train_preview_teacher()
        assert x.updates>2 and not torch.equal(before,x.policy.beliefs.weight)
        assert npfinite(x.last_loss)
        assert x.preview_teacher_games==120 and len(x.preview_data)==1
        assert all(len(s['histories'][seat])==0 or not (s['theme']!='natural' and s['histories'][seat][0]['turn']==0) for s in states for seat in ('p1','p2'))
        result={'state':'passed','seconds':round(time.monotonic()-began,2),'real_local_games':len(states),
            'preview_teacher_games':x.preview_teacher_games,'preview_contexts':len(x.preview_data),'ppo_and_preview_updates':x.updates,
            'learner_decisions':x.learner_decisions,'aggregate_requests':x.decisions,'ppo_loss':x.last_loss,
            'belief_weights_changed':True,'curriculum_counts':x.curriculum_counts,
            'baseline_sha256':hashlib.sha256((ROOT/cfg['initial_checkpoint']).read_bytes()).hexdigest(),
            'device':'cpu','forced_curriculum_previews_excluded':True}
        atomic_json(out/'verification.json',result);print(json.dumps(result,indent=2),flush=True)
    finally:
        for w in x.workers:w.close()
        job.close()


def npfinite(value):return value==value and abs(value)<float('inf')


if __name__=='__main__':
    code=0
    try:main()
    except BaseException:traceback.print_exc();code=1
    sys.stdout.flush();sys.stderr.flush();os._exit(code)
