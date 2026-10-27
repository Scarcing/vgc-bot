"""Frozen seat-paired evaluation on curated teams, with a same-pool pilot reference."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import random
import signal
import sys
import time
import traceback

from .bridge import Bridge
from .evaluate import digest, make_jobs, summarize, paired_interval
from .stage2 import ENCODING, packed_inputs
from .storage import atomic_json, latest_status

ROOT=Path(__file__).resolve().parents[1]


def evaluation_jobs(settings,sizes):
    jobs=[]
    for candidate,opponents in [('stage2_final',settings['opponents']),('pilot_100k',settings['reference_opponents'])]:
        for job in make_jobs({**settings,'opponents':opponents},sizes):
            jobs.append({**job,'candidate':candidate,'job_id':candidate+':'+job['job_id']})
    return jobs


def pilot_view(torch_inputs):
    obs,actions,mask=torch_inputs
    return obs[:,:512],actions[:,:,:128],mask


def candidate_summary(records,settings):
    rows=[]
    for candidate,opponents in [('stage2_final',settings['opponents']),('pilot_100k',settings['reference_opponents'])]:
        rows.extend({'candidate':candidate,**row} for row in summarize([r for r in records if r['candidate']==candidate],opponents,settings['bootstrap_samples']))
    return rows


def reference_comparisons(records,settings):
    result=[]
    for opp in settings['reference_opponents']:
        for split in ('all','validation','test'):
            paired={}
            for r in records:
                if r['opponent']!=opp or (split!='all' and r['split']!=split):
                    continue
                paired.setdefault(r['pair_id'],{}).setdefault(r['candidate'],[]).append(r)
            differences=[]
            for pair in paired.values():
                a,b=pair.get('stage2_final',[]),pair.get('pilot_100k',[])
                if len(a)==len(b)==2 and all(r['score'] is not None for r in a+b):
                    differences.append((sum(r['score'] for r in a)-sum(r['score'] for r in b))/2)
            if differences:
                result.append({'opponent':opp,'split':split,'complete_matchup_pairs':len(differences),
                    'score_difference':sum(differences)/len(differences),
                    'paired_95_interval':paired_interval(differences,samples=settings['bootstrap_samples'])})
    return result


class Evaluator:
    def __init__(self,settings):
        import torch
        from .model import Policy
        from .resources import apply_limits,ResourceMonitor,DutyCycle
        import msvcrt
        self.t,self.settings=torch,settings
        self.out=(ROOT/settings['run_directory']).resolve()
        self.out.relative_to(ROOT)
        self.out.mkdir(parents=True,exist_ok=True)
        self.train=(ROOT/settings['training_directory']).resolve()
        self.locks=[]
        for path in (self.train/'run.lock',self.out/'run.lock'):
            lock=path.open('a+b');lock.seek(0)
            msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
            self.locks.append(lock)
        self.checkpoint=self.train/settings['checkpoint']
        if digest(self.checkpoint)!=settings['checkpoint_sha256']:
            raise RuntimeError('Requested final checkpoint fingerprint mismatch')
        saved=torch.load(self.checkpoint,map_location='cpu',weights_only=False)
        if saved['encoding']!=ENCODING or saved['decisions']<1000000:
            raise RuntimeError('Expected completed million-decision stage-two checkpoint')
        self.cfg=saved['config']
        if hashlib.sha256(json.dumps(self.cfg,sort_keys=True).encode()).hexdigest()!=saved['config_hash']:
            raise RuntimeError('Checkpoint configuration hash mismatch')
        self.corpus_path=self.train/'corpus.json'
        self.corpus=json.loads(self.corpus_path.read_text())
        if digest(self.corpus_path)!=saved['corpus_sha256']:
            raise RuntimeError('Frozen corpus fingerprint mismatch')
        import subprocess
        if subprocess.check_output(['git','-C',str(ROOT/'vendor/pokemon-showdown'),'rev-parse','HEAD'],text=True).strip()!=saved['simulator_commit']:
            raise RuntimeError('Simulator revision mismatch')
        implementation=json.loads((self.train/'implementation.json').read_text())
        if not all(digest(ROOT/name)==value for name,value in implementation['source_sha256'].items()):
            raise RuntimeError('Training encoder/implementation changed since the run')
        self.job=apply_limits(self.cfg['resources'])
        torch.set_num_threads(self.cfg['resources']['torch_threads'])
        torch.set_num_interop_threads(1)
        torch.cuda.set_per_process_memory_fraction(self.cfg['resources']['torch_vram_gib']*1024**3/torch.cuda.get_device_properties(0).total_memory)
        self.monitor=ResourceMonitor(self.cfg['resources'],ROOT);self.monitor.start()
        self.duty=DutyCycle(self.cfg['resources']['gpu_work_duty_fraction'])
        self.models={}
        self.models['stage2_final']=Policy(self.cfg['model']).cuda().eval()
        self.models['stage2_final'].load_state_dict(saved['policy'])
        self.weights={'stage2_final':self.checkpoint,'pilot_100k':ROOT/self.cfg['initial_checkpoint']}
        history=sorted(self.train.glob('league-*.pt'))
        if not history:
            raise RuntimeError('Missing frozen league opponents')
        middle=min(history,key=lambda p:abs(int(p.stem.split('-')[1])-saved['games']/2))
        self.weights.update(stage2_early=history[0],stage2_middle=middle,stage2_recent=history[-1])
        pilot=torch.load(self.weights['pilot_100k'],map_location='cpu',weights_only=False)
        if digest(self.weights['pilot_100k'])!=self.cfg['initial_checkpoint_sha256']:
            raise RuntimeError('Original pilot checkpoint changed')
        self.models['pilot_100k']=Policy(pilot['config']['model']).cuda().eval()
        self.models['pilot_100k'].load_state_dict(pilot['policy'])
        for key in ('stage2_early','stage2_middle','stage2_recent'):
            self.models[key]=Policy(self.cfg['model']).cuda().eval()
            self.models[key].load_state_dict(torch.load(self.weights[key],map_location='cuda',weights_only=True))
        # Both file hashes and in-memory tensors must remain unchanged.
        for model in self.models.values():
            model.requires_grad_(False)
        self.parameter_digests={k:self.model_digest(v) for k,v in self.models.items()}
        self.fingerprints={k:digest(path) for k,path in self.weights.items()}
        self.manifest={'schema':2,'settings':settings,'checkpoint':str(self.checkpoint),'training_games':saved['games'],
            'training_decisions':saved['decisions'],'optimizer_updates':saved['updates'],'encoding':ENCODING,
            'weights':{k:{'path':str(p),'sha256':self.fingerprints[k]} for k,p in self.weights.items()},
            'corpus_sha256':digest(self.corpus_path),'simulator_commit':saved['simulator_commit'],
            'evaluation_source_sha256':digest(Path(__file__)),
            'method':'Identical matchup/seed schedule for all opponents and pilot reference; each learner team is played from both seats; stochastic policy sampling seeded per seat/game.',
            'limitations':['26 validation and 13 held-out curated teams; repeated teams limit population-level claims.',
                '95% intervals bootstrap seat-swapped matchup pairs, not independent team families.',
                'Baselines/historical policies were training opponents; these scores cannot establish a ladder rating.',
                'The held-out test pool is consumed by this evaluation; future tuning requires a fresh final holdout.']}
        manifest_path=self.out/'manifest.json'
        if manifest_path.exists() and json.loads(manifest_path.read_text())!=self.manifest:
            raise RuntimeError('Frozen evaluation manifest changed; use another output directory')
        atomic_json(manifest_path,self.manifest)
        self.records=[]
        if (self.out/'games.jsonl').exists():
            self.records=[json.loads(line) for line in (self.out/'games.jsonl').read_text().splitlines() if line.strip()]
        self.completed={r['job_id'] for r in self.records}
        if len(self.completed)!=len(self.records):
            raise RuntimeError('Duplicate evaluation result IDs')
        self.jobs=evaluation_jobs(settings,{s:len(self.corpus[s]) for s in settings['splits']})
        atomic_json(self.out/'schedule.json',self.jobs)
        self.workers=[]
        self.stop=False;self.last_status=0;self.began=time.monotonic()
        signal.signal(signal.SIGINT,lambda *_:setattr(self,'stop',True))
        signal.signal(signal.SIGTERM,lambda *_:setattr(self,'stop',True))

    @staticmethod
    def model_digest(model):
        h=hashlib.sha256()
        for name,tensor in model.state_dict().items():
            h.update(name.encode());h.update(tensor.detach().cpu().contiguous().numpy().tobytes())
        return h.hexdigest()

    def start_workers(self):
        for bridge in self.workers:
            bridge.close()
        self.workers=[Bridge(self.cfg['node'],ROOT,self.out/f'simulator-{i}.log') for i in range(self.settings['parallel_battles'])]

    def publish(self,state,**extra):
        payload={'state':state,'pid':os.getpid(),'updated_at_unix':time.time(),'completed_games':len(self.records),
            'target_games':len(self.jobs),'session_seconds':round(time.monotonic()-self.began,1),
            'resources':self.monitor.latest,'guardrails':self.cfg['resources'],'effective_windows_limits':self.job.verified,
            'training_decisions':self.manifest['training_decisions'],'checkpoint':self.checkpoint.name,**extra}
        try:
            atomic_json(self.out/'status.json',payload,timeout=.3)
        except OSError:
            try: atomic_json(self.out/'status-fallback.json',payload,timeout=.3)
            except OSError: pass

    def controls(self):
        while True:
            try: action=json.loads((self.out/'control.json').read_text()).get('action','run')
            except FileNotFoundError: action='run'
            except (OSError,ValueError): action='pause'
            if self.stop or action=='stop':
                raise InterruptedError('Frozen evaluation stopped')
            if not self.monitor.reason and action!='pause': break
            self.publish('paused',reason=self.monitor.reason or 'User pause')
            time.sleep(1)
        if time.monotonic()-self.last_status>=2:
            self.publish('evaluating');self.last_status=time.monotonic()

    def batch(self,jobs):
        t=self.t
        states=[]
        for i,job in enumerate(jobs):
            teams=[self.corpus[job['split']][n]['packed'] for n in job['team_indices']]
            if job['swap']: teams.reverse()
            seat='p1' if job['swap']==0 else 'p2'
            states.append({'job':job,'seat':seat,'done':False,'winner':None,'requests':0,'unavailable':0,
                'friendly':0,'attacks':0,'orders':[],'turn':0,'entropy':[],'batch_latency':[],
                'rng':random.Random(job['policy_seed']),
                'hidden':{s:t.zeros(1,self.cfg['model']['hidden'],device='cuda') for s in ('p1','p2')},
                'generators':{s:t.Generator(device='cuda').manual_seed(job['policy_seed']+(0 if s==seat else 1)) for s in ('p1','p2')}})
            self.workers[i].send({'type':'start','teams':teams,'seed':job['battle_seed'],'baselines':True,'encoding':'structured-v2'})
        while not all(s['done'] for s in states):
            self.controls()
            pending={}
            for i,s in enumerate(states):
                if s['done']: continue
                msg=self.workers[i].receive()
                if msg['type']=='choice_unavailable': s['unavailable']+=1;continue
                if msg['type']=='end': s['done']=True;s['winner']=msg['winner'];continue
                if msg['type']!='request': raise RuntimeError(str(msg))
                s['requests']+=1;s['turn']=max(s['turn'],msg['turn'])
                if s['requests']>self.cfg['max_requests_per_game']:
                    raise RuntimeError('Request ceiling; discard batch, do not score fabricated losses')
                own=msg['seat']==s['seat']
                role=s['job']['candidate'] if own else s['job']['opponent']
                if role in ('random','max_power','type_heuristic'):
                    if role=='random' or msg['phase']!='move': index=s['rng'].randrange(len(msg['choices']))
                    else:
                        key='power' if role=='max_power' else 'heuristic'
                        scores=[x[key] for x in msg['baseline']];best=max(scores)
                        index=s['rng'].choice([j for j,x in enumerate(scores) if math.isclose(x,best)])
                    self.send(i,msg,index)
                else:
                    pending.setdefault(role,[]).append((i,msg,own))
            for role,group in pending.items():
                inputs=packed_inputs(t,[msg for _,msg,_ in group],'cuda')
                if role=='pilot_100k': inputs=pilot_view(inputs)
                obs,actions,mask=inputs
                hidden=t.cat([states[i]['hidden'][msg['seat']] for i,msg,_ in group])
                began=time.monotonic()
                with t.inference_mode():
                    dist,_,next_hidden=self.models[role].forward_batch(obs,actions,hidden,mask)
                    indices=[int(t.multinomial(dist.probs[row],1,generator=states[i]['generators'][msg['seat']]).item()) for row,(i,msg,_) in enumerate(group)]
                    entropies=dist.entropy().cpu().tolist()
                self.duty.finish(began)
                latency=time.monotonic()-began
                for row,(i,msg,own) in enumerate(group):
                    s=states[i];s['hidden'][msg['seat']]=next_hidden[row:row+1]
                    index=indices[row]
                    if own:
                        s['friendly']+=msg['baseline'][index]['friendlyDamage'];s['attacks']+=msg['baseline'][index]['attacks']
                        s['entropy'].append(entropies[row]/max(math.log(len(msg['choices'])),1e-9))
                        s['batch_latency'].append(latency)
                        if len(s['orders'])<4: s['orders'].append(msg['choices'][index])
                    self.send(i,msg,index)
        rows=[]
        for s in states:
            score=.5 if s['winner'] is None else float(s['winner']==('Learner1' if s['seat']=='p1' else 'Learner2'))
            job=s['job']
            rows.append({**job,'score':score,'winner':s['winner'],'requests':s['requests'],'turns':s['turn'],
                'learner_team_id':self.corpus[job['split']][job['team_indices'][0]]['id'],
                'opponent_team_id':self.corpus[job['split']][job['team_indices'][1]]['id'],
                'unavailable_choices':s['unavailable'],'friendly_target_attacks':s['friendly'],'damaging_actions':s['attacks'],
                'mean_normalized_policy_entropy':sum(s['entropy'])/max(len(s['entropy']),1),
                'max_policy_batch_seconds':max(s['batch_latency'],default=0),'sample_orders':s['orders']})
        return rows

    def send(self,i,msg,index):
        self.workers[i].send({'type':'choose','seat':msg['seat'],'id':msg['id'],'index':index})

    def verify_frozen(self):
        if any(digest(p)!=self.fingerprints[k] for k,p in self.weights.items()):
            raise RuntimeError('A frozen weight file changed during evaluation')
        if digest(self.corpus_path)!=self.manifest['corpus_sha256']:
            raise RuntimeError('Frozen corpus changed during evaluation')
        if any(self.model_digest(v)!=self.parameter_digests[k] for k,v in self.models.items()):
            raise RuntimeError('In-memory policy parameters changed during evaluation')

    def report(self):
        rows=candidate_summary(self.records,self.settings)
        comparisons=reference_comparisons(self.records,self.settings)
        behavior=[]
        for candidate in ('stage2_final','pilot_100k'):
            for split in ('all','validation','test'):
                games=[r for r in self.records if r['candidate']==candidate and r['score'] is not None and (split=='all' or r['split']==split)]
                behavior.append({'candidate':candidate,'split':split,'games':len(games),
                    'friendly_target_attacks':sum(r['friendly_target_attacks'] for r in games),
                    'damaging_actions':sum(r['damaging_actions'] for r in games),
                    'unavailable_choices':sum(r['unavailable_choices'] for r in games)})
        atomic_json(self.out/'summary.json',{'results':rows,'reference_comparisons':comparisons,'behavior':behavior,'completed_games':len(self.records)})
        lines=['# Frozen stage-two evaluation','',f"Final checkpoint: `{self.checkpoint.name}`; {self.manifest['training_decisions']:,} training decisions across {self.manifest['training_games']:,} games.",
            '',f'Completed evaluation games: {len(self.records):,} / {len(self.jobs):,}. No optimizer is constructed and every model is frozen.',
            '','| Candidate | Opponent | Pool | W–D–L | Score | 95% paired interval | Errors |',
            '| --- | --- | --- | --- | --- | --- | --- |']
        for r in rows:
            score='n/a' if r['score'] is None else f"{r['score']:.1%}"
            a,b=r['paired_95_interval'];interval='n/a' if a is None else f'{a:.1%}–{b:.1%}'
            lines.append(f"| {r['candidate']} | {r['opponent']} | {r['split']} | {r['wins']}–{r['draws']}–{r['losses']} | {score} | {interval} | {r['errors']} |")
        lines+=['','## Improvement over the original pilot on identical curated matchups','',
            '| Opponent | Pool | Stage-two minus pilot score | 95% paired interval |','| --- | --- | --- | --- |']
        for r in comparisons:
            a,b=r['paired_95_interval']
            lines.append(f"| {r['opponent']} | {r['split']} | {r['score_difference']*100:+.1f} percentage points | {a*100:+.1f} to {b*100:+.1f} |")
        lines+=['','## Interpretation limits','']+['- '+line for line in self.manifest['limitations']]
        lines+=['','Direct partner-targeted attacks are counted for audit; some can be intentional strategies. Spread-move collateral damage is not counted by this metric.',
            'The old pilot is evaluated on the same curated teams here. Its earlier scores on generated teams are a different benchmark.',
            'No public-server challenge or ladder search occurs in this evaluator.']
        (self.out/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')

    def run(self):
        try:
            self.start_workers();self.publish('evaluating')
            todo=[job for job in self.jobs if job['job_id'] not in self.completed]
            consecutive_failures=0
            for start in range(0,len(todo),len(self.workers)):
                jobs=todo[start:start+len(self.workers)]
                self.controls()
                try:
                    rows=self.batch(jobs);consecutive_failures=0
                except (RuntimeError,TimeoutError,BrokenPipeError) as exc:
                    consecutive_failures+=1
                    rows=[{**job,'score':None,'error':str(exc)} for job in jobs]
                    self.start_workers()
                with (self.out/'games.jsonl').open('a',encoding='utf-8') as f:
                    for row in rows: f.write(json.dumps(row)+'\n')
                    f.flush()
                self.records.extend(rows)
                if len(self.records)%200<len(self.workers):
                    self.report();self.publish('evaluating')
                    print(f'Evaluated {len(self.records)}/{len(self.jobs)} frozen games',flush=True)
                if consecutive_failures>=3:
                    raise RuntimeError('Three consecutive evaluation batches failed; inspect diagnostics')
            self.verify_frozen();self.report()
            atomic_json(self.out/'integrity.json',{'verified_at_unix':time.time(),'file_weights_unchanged':True,
                'in_memory_weights_unchanged':True,'corpus_unchanged':True,'fingerprints':self.fingerprints})
            self.publish('complete',report=str(self.out/'report.md'))
        except InterruptedError as exc:
            self.report();self.publish('stopped',reason=str(exc))
        except BaseException as exc:
            self.report();self.publish('failed',reason=str(exc));raise
        finally:
            for bridge in self.workers: bridge.close()
            self.monitor.close()
            for lock in self.locks: lock.close()
            self.job.close()


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['run','status','pause','resume','stop'],default='status',nargs='?')
    parser.add_argument('--config',default='configs/stage2-evaluation.json')
    args=parser.parse_args()
    settings=json.loads((ROOT/args.config).read_text())
    out=(ROOT/settings['run_directory']).resolve();out.relative_to(ROOT)
    if args.command=='status': print(json.dumps(latest_status(out/'status.json'),indent=2))
    elif args.command in ('pause','resume','stop'):
        atomic_json(out/'control.json',{'action':'run' if args.command=='resume' else args.command})
        print('Evaluation control requested; check status for acknowledgement.')
    else:
        if (out/'control.json').exists() and json.loads((out/'control.json').read_text()).get('action')=='stop':
            atomic_json(out/'control.json',{'action':'run'})
        Evaluator(settings).run()


if __name__=='__main__':
    code=0
    try: main()
    except BaseException: traceback.print_exc();code=1
    sys.stdout.flush();sys.stderr.flush()
    if 'torch' in sys.modules and sys.modules['torch'].cuda.is_initialized(): os._exit(code)
    sys.exit(code)
