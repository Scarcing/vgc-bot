"""Frozen, paired offline evaluation. No optimizer or public-server connection."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import random
import signal
import time

from .storage import atomic_json, latest_status

ROOT = Path(__file__).resolve().parents[1]
OUT = ROOT / 'artifacts' / 'evaluation'


def digest(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def paired_interval(scores, seed=42, samples=3000):
    import numpy as np
    if not scores: return [None, None]
    a = np.asarray(scores, dtype=float)
    indices = np.random.default_rng(seed).integers(0, len(a), size=(samples, len(a)))
    return [round(float(x), 4) for x in np.quantile(a[indices].mean(axis=1), [.025, .975])]


def summarize(records, opponents, samples=3000):
    result = []
    for opponent in opponents:
        for split in ('all', 'validation', 'test'):
            rows = [r for r in records if r['opponent'] == opponent and (split == 'all' or r['split'] == split)]
            pairs = {}
            for row in rows:
                pairs.setdefault(row['pair_id'], []).append(row)
            complete = [sum(r['score'] for r in p) / 2 for p in pairs.values() if len(p) == 2 and all(r['score'] is not None for r in p)]
            games = [r for r in rows if r['score'] is not None]
            if not rows: continue
            result.append({'opponent':opponent,'split':split,'games':len(games),
                           'wins':sum(r['score'] == 1 for r in games),'draws':sum(r['score'] == .5 for r in games),
                           'losses':sum(r['score'] == 0 for r in games),
                           'errors':sum(r['score'] is None for r in rows),
                           'score':sum(r['score'] for r in games)/len(games) if games else None,
                           'complete_pairs':len(complete), 'paired_95_interval':paired_interval(complete, samples=samples)})
    return result


class Evaluator:
    def __init__(self, settings):
        import torch
        from .model import Policy
        from .resources import apply_limits, ResourceMonitor, DutyCycle
        from .bridge import Bridge
        self.torch, self.settings = torch, settings
        OUT.mkdir(parents=True, exist_ok=True)
        import msvcrt
        self.lock = (ROOT/'artifacts/pipeline/run.lock').open('a+b')
        self.lock.seek(0)
        msvcrt.locking(self.lock.fileno(), msvcrt.LK_NBLCK, 1)
        self.cfg = json.loads((ROOT/'configs/pipeline.json').read_text())
        self.job = apply_limits(self.cfg['resources'])
        torch.set_num_threads(self.cfg['resources']['torch_threads'])
        torch.set_num_interop_threads(1)
        torch.cuda.set_per_process_memory_fraction(self.cfg['resources']['torch_vram_gib']*1024**3/torch.cuda.get_device_properties(0).total_memory)
        self.monitor = ResourceMonitor(self.cfg['resources'],ROOT)
        self.monitor.start()
        self.duty = DutyCycle(self.cfg['resources']['gpu_work_duty_fraction'])
        self.checkpoint = ROOT/'artifacts/pipeline'/json.loads((ROOT/'artifacts/pipeline/latest.json').read_text())['path']
        saved = torch.load(self.checkpoint,map_location='cuda',weights_only=False)
        self.policy = Policy(self.cfg['model']).cuda().eval()
        self.policy.load_state_dict(saved['policy'])
        self.untrained = Policy(self.cfg['model']).cuda().eval()
        torch.manual_seed(settings['seed'])
        # Reset every untrained parameter after fixing the seed.
        self.untrained = Policy(self.cfg['model']).cuda().eval()
        self.history = Policy(self.cfg['model']).cuda().eval()
        self.corpus_path=ROOT/'artifacts/pipeline/corpus.json'
        self.corpus=json.loads(self.corpus_path.read_text())
        if digest(self.corpus_path) != saved['corpus_sha256']: raise RuntimeError('Corpus/checkpoint mismatch')
        self.history_paths=sorted((ROOT/'artifacts/pipeline').glob('league-*.pt'))
        if not self.history_paths: raise RuntimeError('No frozen historical snapshots')
        self.fingerprints={'checkpoint':digest(self.checkpoint),'corpus':digest(self.corpus_path)}
        self.source_commit=saved['simulator_commit']
        self.bridge=Bridge(self.cfg['node'],ROOT,OUT/'simulator.log')
        self.records=[]
        path=OUT/'games.jsonl'
        if path.exists():
            self.records=[json.loads(line) for line in path.read_text().splitlines() if line.strip()]
        self.completed={r['job_id'] for r in self.records}
        self.began=time.monotonic()
        self.last_status=0
        self.stop=False
        signal.signal(signal.SIGINT,lambda *_:setattr(self,'stop',True))
        self.build_manifest()

    def build_manifest(self):
        manifest={'schema':1,'settings':self.settings,'checkpoint':self.checkpoint.name,
                  'fingerprints':self.fingerprints,'simulator_commit':self.source_commit,
                  'encoding':'hashed-cts-request512-joint128-gru128-v1',
                  'opponent_weights':{p.name:digest(p) for p in (self.history_paths[0],self.history_paths[-1])},
                  'methods':'Each pair uses the same teams and simulator seed, with the learner changing seats; policy sampling seeded separately by game.',
                  'limitations':['Generated random-doubles starter teams, not a tournament team corpus.',
                                 'Historical snapshots cover only the end of the pilot, not its initial training.',
                                 'Intervals resample complete seat-swapped pairs; team reuse limits population-level generalization.']}
        path=OUT/'manifest.json'
        if path.exists() and json.loads(path.read_text())!=manifest:
            raise RuntimeError('Evaluation manifest changed; use a fresh evaluation directory')
        atomic_json(path,manifest)

    def publish(self,state,**extra):
        value={'state':state,'pid':os.getpid(),'updated_at_unix':time.time(),'completed_games':len(self.records),
               'target_games':self.settings['games_per_opponent']*len(self.settings['opponents']),
               'resources':self.monitor.latest,'effective_windows_limits':self.job.verified,**extra}
        try: atomic_json(OUT/'status.json',value,timeout=.3)
        except OSError:
            try: atomic_json(OUT/'status-fallback.json',value,timeout=.3)
            except OSError: pass

    def controls(self):
        while True:
            control=latest_control()
            if self.stop or control=='stop': raise InterruptedError('Evaluation stopped')
            if not self.monitor.reason and control!='pause': break
            self.publish('paused',reason=self.monitor.reason or 'User pause')
            time.sleep(1)
        if time.monotonic()-self.last_status>2:
            self.publish('evaluating')
            self.last_status=time.monotonic()

    def choose(self,msg,model,generator):
        t=self.torch
        started=time.monotonic()
        with t.inference_mode():
            obs=t.tensor(msg['observation'],device='cuda').unsqueeze(0)
            actions=t.tensor(msg['actions'],device='cuda')
            dist,_,hidden=model(obs,actions,self.hidden[msg['seat']])
            index=int(t.multinomial(dist.probs,1,generator=generator).item())
            self.hidden[msg['seat']]=hidden
        self.duty.finish(started)
        return index

    def game(self,job):
        t=self.torch
        learner_seat='p1' if job['swap']==0 else 'p2'
        packed=[self.corpus[job['split']][i]['packed'] for i in job['team_indices']]
        if job['swap']: packed.reverse()
        self.hidden={s:t.zeros(1,self.policy.hidden,device='cuda') for s in ('p1','p2')}
        generators={s:t.Generator(device='cuda').manual_seed(job['policy_seed']+(0 if s==learner_seat else 1)) for s in self.hidden}
        rng=random.Random(job['policy_seed'])
        self.bridge.send({'type':'start','teams':packed,'seed':job['battle_seed'],'baselines':True})
        requests=0; unavailable=0; friendly=0; attack_actions=0; latency=[]; choices=[]
        began=time.monotonic()
        while True:
            self.controls()
            msg=self.bridge.receive()
            if msg['type']=='choice_unavailable': unavailable+=1; continue
            if msg['type']=='end':
                result=0.5 if msg['winner'] is None else float(msg['winner']==('Learner1' if learner_seat=='p1' else 'Learner2'))
                return {'score':result,'winner':msg['winner'],'requests':requests,'unavailable_choices':unavailable,
                        'friendly_target_attacks':friendly,'damaging_actions':attack_actions,
                        'learner_inference_max_seconds':max(latency,default=0),
                        'seconds':round(time.monotonic()-began,3),'sample_orders':choices[:4]}
            if msg['type']!='request': raise RuntimeError(str(msg))
            requests+=1
            if requests>self.cfg['max_requests_per_game']: raise RuntimeError('Request limit; not scored as a loss')
            own=msg['seat']==learner_seat
            if own:
                start=time.monotonic(); index=self.choose(msg,self.policy,generators[msg['seat']]); latency.append(time.monotonic()-start)
                friendly+=msg['baseline'][index]['friendlyDamage']; attack_actions+=msg['baseline'][index]['attacks']
                choices.append(msg['choices'][index])
            elif job['opponent']=='random' or (job['opponent'] in ('max_power','type_heuristic') and msg['phase'] in ('preview','switch')):
                index=rng.randrange(len(msg['choices']))
            elif job['opponent'] in ('max_power','type_heuristic'):
                key='power' if job['opponent']=='max_power' else 'heuristic'
                scores=[d[key] for d in msg['baseline']]
                best=max(scores); index=rng.choice([i for i,x in enumerate(scores) if math.isclose(x,best)])
            else:
                model=self.untrained if job['opponent']=='untrained' else self.history
                index=self.choose(msg,model,generators[msg['seat']])
            self.bridge.send({'type':'choose','seat':msg['seat'],'id':msg['id'],'index':index})

    def run(self):
        from .bridge import Bridge
        try:
            jobs=make_jobs(self.settings,{s:len(self.corpus[s]) for s in self.settings['splits']})
            atomic_json(OUT/'schedule.json',jobs)
            consecutive_errors=0
            for job in jobs:
                if job['job_id'] in self.completed: continue
                self.controls()
                if job['opponent'].startswith('historical'):
                    p=self.history_paths[0] if job['opponent']=='historical_oldest' else self.history_paths[-1]
                    self.history.load_state_dict(self.torch.load(p,map_location='cuda',weights_only=True))
                try:
                    result=self.game(job); consecutive_errors=0
                except (RuntimeError,TimeoutError,BrokenPipeError) as exc:
                    result={'score':None,'error':str(exc)}; consecutive_errors+=1
                    self.bridge.close(); self.bridge=Bridge(self.cfg['node'],ROOT,OUT/'simulator.log')
                row={**job,**result}
                with (OUT/'games.jsonl').open('a',encoding='utf-8') as f: f.write(json.dumps(row)+'\n')
                self.records.append(row)
                if len(self.records)%50==0:
                    self.publish('evaluating')
                    print(f'Evaluated {len(self.records)}/{len(jobs)} games',flush=True)
                    self.report()
                if consecutive_errors>=3: raise RuntimeError('Three consecutive evaluation errors')
            self.report()
            if digest(self.checkpoint)!=self.fingerprints['checkpoint']: raise RuntimeError('Checkpoint file changed during evaluation')
            self.publish('complete',summary_path=str(OUT/'report.md'))
        except InterruptedError:
            self.report(); self.publish('stopped'); return
        except BaseException as exc:
            self.report(); self.publish('failed',reason=str(exc)); raise
        finally:
            self.bridge.close(); self.monitor.close(); self.lock.close()

    def report(self):
        rows=summarize(self.records,self.settings['opponents'],self.settings['bootstrap_samples'])
        atomic_json(OUT/'summary.json',{'results':rows,'completed_games':len(self.records)})
        lines=['# Frozen pilot evaluation','',f'Checkpoint: `{self.checkpoint.name}`. No training updates occur during evaluation.','',
               '| Opponent | Pool | W–D–L | Score | 95% paired interval | Errors |',
               '| --- | --- | --- | --- | --- | --- |']
        for r in rows:
            score='n/a' if r['score'] is None else f"{r['score']:.1%}"
            ci=r['paired_95_interval']; interval='n/a' if ci[0] is None else f'{ci[0]:.1%}–{ci[1]:.1%}'
            lines.append(f"| {r['opponent']} | {r['split']} | {r['wins']}–{r['draws']}–{r['losses']} | {score} | {interval} | {r['errors']} |")
        lines+=['','Intervals resample complete seat-swapped matchup pairs, not independent turns. Team reuse means these intervals do not establish generalization to the whole metagame.',
                'The test pool contains generated random-doubles teams, not expert tournament teams. Recent league snapshots cover only the final part of pilot training.',
                'Challenge results against a named bot cannot be converted directly into a Showdown ladder rating.']
        (OUT/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')


def make_jobs(settings,sizes):
    n=settings['games_per_opponent']; splits=settings['splits']
    if n % (2*len(splits)): raise ValueError('Game count must divide evenly into seat-swapped pairs and splits')
    jobs=[]
    for opponent in settings['opponents']:
        for split in splits:
            rng=random.Random(f"{settings['seed']}:{split}")
            for pair in range(n//(2*len(splits))):
                teams=[rng.randrange(sizes[split]) for _ in range(2)]
                battle=[rng.randrange(65536) for _ in range(4)]
                policy_seed=rng.randrange(2**31)
                for swap in (0,1):
                    jobs.append({'job_id':f'{opponent}:{split}:{pair}:{swap}','pair_id':f'{split}:{pair}',
                                 'opponent':opponent,'split':split,'swap':swap,'team_indices':teams,
                                 'battle_seed':battle,'policy_seed':policy_seed+swap*100000})
    return jobs


def latest_control():
    try: return json.loads((OUT/'control.json').read_text()).get('action','run')
    except FileNotFoundError: return 'run'
    except (OSError,ValueError): return 'pause'


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['run','status','pause','resume','stop'],default='status',nargs='?')
    args=parser.parse_args()
    if args.command=='status': print(json.dumps(latest_status(OUT/'status.json'),indent=2)); return
    if args.command in ('pause','resume','stop'):
        atomic_json(OUT/'control.json',{'action':'run' if args.command=='resume' else args.command}); print('Evaluation control updated'); return
    settings=json.loads((ROOT/'configs/evaluation.json').read_text())
    Evaluator(settings).run()


if __name__=='__main__': main()
