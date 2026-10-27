"""Paired full-battle preview experiments; frozen policies, local simulations, no private input leakage."""
import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import time
import traceback

import torch
from .bridge import Bridge
from .model4 import Policy4
from .stage4 import packed3
from .resources import apply_limits,ResourceMonitor,DutyCycle
from .storage import atomic_json

ROOT=Path(__file__).resolve().parents[1]


def wilson(wins,n):
    z=1.96;center=(wins/n+z*z/(2*n))/(1+z*z/n)
    half=z*math.sqrt(wins/n*(1-wins/n)/n+z*z/(4*n*n))/(1+z*z/n)
    return [max(0,center-half),min(1,center+half)]


def run(checkpoint,out,seeds=4):
    if not 2<=seeds<=16:raise ValueError('Paired seed count must be 2–16')
    if out.exists():raise RuntimeError('Preserve prior experiments; choose a new output directory')
    out.mkdir(parents=True)
    saved=torch.load(checkpoint,map_location='cpu',weights_only=False);cfg=saved['config']
    fingerprint=hashlib.sha256(checkpoint.read_bytes()).hexdigest()
    job=apply_limits(cfg['resources']);monitor=ResourceMonitor(cfg['resources'],ROOT);monitor.start()
    torch.set_num_threads(cfg['resources']['torch_threads']);torch.set_num_interop_threads(1)
    torch.cuda.set_per_process_memory_fraction(cfg['resources']['torch_vram_gib']*1024**3/torch.cuda.get_device_properties(0).total_memory)
    model=Policy4(cfg['model']).cuda().eval();model.load_state_dict(saved['policy']);model.requires_grad_(False)
    duty=DutyCycle(cfg['resources']['gpu_work_duty_fraction'])
    own=json.loads((ROOT/'data/curated/benchmark-team.json').read_text())
    corpus=json.loads((ROOT/'artifacts/stage3/corpus.json').read_text())
    foe=next(t for t in corpus['train'] if t['id']=='MC451')
    workers=[Bridge(cfg['node'],ROOT,out/f'simulator-{i}.log',script='tools/stage4_bridge.cjs') for i in range(4)]
    started=time.monotonic();results=[]
    def controls():
        while True:
            if time.monotonic()-started>180:raise TimeoutError('Three-minute preview-lab budget')
            if (out/'control.json').exists() and json.loads((out/'control.json').read_text()).get('action')=='stop':raise InterruptedError('User stop')
            if not monitor.reason:return
            atomic_json(out/'status.json',{'state':'paused_resource','reason':monitor.reason,'updated_at_unix':time.time()});time.sleep(1)
    def infer(messages,hidden):
        began=time.monotonic()
        with torch.inference_mode():
            obs,actions,mask,classes=packed3(torch,messages,'cuda')
            dist,_,h=model.forward_batch(obs,actions,hidden,mask,classes)
        duty.finish(began);return dist,h
    try:
        controls()
        workers[0].send({'type':'start','teams':[own['packed'],foe['packed']],'seed':[31,41,59,26],'audit':True})
        preview=workers[0].receive();assert preview['phase']=='preview'
        other_preview=workers[0].receive();assert other_preview['phase']=='preview'
        dist,_=infer([preview],torch.zeros(1,model.hidden,device='cuda'))
        # One preferred ordered lead per subset: every one of the 15 subsets is covered.
        groups={}
        for i,choice in enumerate(preview['choices']):groups.setdefault(''.join(sorted(choice[5:])),[]).append(i)
        candidates=[max(indices,key=lambda i:float(dist.probs[0,i])) for indices in groups.values()]
        orders=[preview['choices'][i] for i in candidates]
        own_species=[p['details'].split(',')[0] for p in preview['evidence']['request']['side']['pokemon']] if 'evidence' in preview else None
        jobs=[(order,seed) for order in orders for seed in range(seeds)]
        # Reset torch per paired experiment; each seed/candidate combination is reproducible.
        for offset in range(0,len(jobs),len(workers)):
            controls();states=[]
            for worker,(order,seed) in zip(workers,jobs[offset:offset+len(workers)]):
                seat='p1' if seed%2==0 else 'p2';teams=[own['packed'],foe['packed']] if seat=='p1' else [foe['packed'],own['packed']]
                worker.send({'type':'start','teams':teams,'seed':[2026,1020,seed+1,37]})
                states.append({'seat':seat,'order':order,'seed':seed,'done':False,'requests':0,
                    'hidden':{s:torch.zeros(1,model.hidden,device='cuda') for s in ('p1','p2')}})
            while not all(s['done'] for s in states):
                controls();batch=[]
                for i,state in enumerate(states):
                    if state['done']:continue
                    msg=workers[i].receive()
                    if msg['type']=='choice_unavailable':raise RuntimeError('Unavailable choice invalidates a paired experiment')
                    if msg['type']=='end':
                        state['done']=True;state['result']=.5 if msg['winner'] is None else float(msg['winner']==('Learner1' if state['seat']=='p1' else 'Learner2'));continue
                    if msg['type']!='request':raise RuntimeError(str(msg))
                    state['requests']+=1
                    if state['requests']>600:raise RuntimeError('Paired game request ceiling')
                    batch.append((i,msg))
                if not batch:continue
                dist,h=infer([m for _,m in batch],torch.cat([states[i]['hidden'][m['seat']] for i,m in batch]))
                for j,(i,msg) in enumerate(batch):
                    state=states[i];state['hidden'][msg['seat']]=h[j:j+1]
                    if msg['phase']=='preview' and msg['seat']==state['seat']:index=msg['choices'].index(state['order'])
                    else:
                        # Per-game generator separates action randomness from job scheduling.
                        torch.manual_seed(20261020+state['seed']*1000+state['requests'])
                        index=int(torch.multinomial(dist.probs[j],1))
                    workers[i].send({'type':'choose','seat':msg['seat'],'id':msg['id'],'index':index})
            results.extend({k:s[k] for k in ('seat','order','seed','result','requests')} for s in states)
            atomic_json(out/'status.json',{'state':'running','completed_games':len(results),'target_games':len(jobs),'updated_at_unix':time.time(),'resources':monitor.latest})
            atomic_json(out/'results.json',results)
        rankings=[]
        for order in orders:
            scores=[r['result'] for r in results if r['order']==order];wins=sum(x==1 for x in scores);draws=sum(x==.5 for x in scores)
            rankings.append({'order':order,'species_indices':[int(x)-1 for x in order[5:]],'games':len(scores),'wins':wins,'draws':draws,
                             'score':sum(scores)/len(scores),'win_rate_wilson95':wilson(wins,len(scores))})
        report={'checkpoint':str(checkpoint),'weights_unchanged':hashlib.sha256(checkpoint.read_bytes()).hexdigest()==fingerprint,
            'own_team':own['id'],'opponent_fixture':foe['id'],'opponent_pool_split':'train','own_species':own_species,
            'paired_seeds':seeds,'games':len(results),'seconds':round(time.monotonic()-started,2),
            'scope':'All 15 subsets; one policy-selected lead order per subset, shared engine seeds and both seats. Frozen novice self-play, not expert labels or live opponent sets.',
            'label_quality':'Exploratory Monte Carlo labels only. Wide intervals; no claim the leading selection is optimal. Do not treat these as gold supervision.',
            'rankings':sorted(rankings,key=lambda r:r['score'],reverse=True)}
        assert report['weights_unchanged'];atomic_json(out/'report.json',report)
        atomic_json(out/'status.json',{'state':'complete','completed_games':len(results),'updated_at_unix':time.time()})
        return report
    except BaseException as exc:
        atomic_json(out/'status.json',{'state':'failed','reason':str(exc),'completed_games':len(results),'updated_at_unix':time.time()});raise
    finally:
        for worker in workers:worker.close()
        monitor.close();job.close()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--checkpoint',type=Path,required=True);p.add_argument('--out',type=Path,default=ROOT/'artifacts/stage4-preview-lab');p.add_argument('--seeds',type=int,default=4);a=p.parse_args();code=0
    try:
        report=run(a.checkpoint,a.out,a.seeds);print(json.dumps({k:report[k] for k in ('games','seconds','weights_unchanged','label_quality')},indent=2))
    except BaseException:traceback.print_exc();code=1
    sys.stdout.flush();sys.stderr.flush()
    if torch.cuda.is_initialized():os._exit(code)
    sys.exit(code)
