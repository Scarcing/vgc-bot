"""Resumable, frozen three-checkpoint comparison; local player views only."""
from __future__ import annotations

import argparse
import ctypes
import hashlib
import itertools
import json
import math
import os
from pathlib import Path
import random
import signal
import sqlite3
import sys
import time
import traceback

from .storage import atomic_json,latest_status

ROOT=Path(__file__).resolve().parents[1]
DEFAULT='configs/compare5-20261104.json'


def digest(path):return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def read_json(path,default):
    try:return json.loads(Path(path).read_text(encoding='utf-8'))
    except (OSError,ValueError):return default


def control(out):return read_json(out/'control.json',{'action':'pause','reason':'Control file unavailable'})


def apply_scheduled_pause(out,pause_at,now):
    """One persistent latch: the old schedule never cancels a later manual resume."""
    marker=out/'scheduled-pause.json'
    if now<pause_at or read_json(marker,{}).get('applied'):return False
    current=control(out)
    if current.get('action')!='stop':
        atomic_json(out/'control.json',{'action':'pause','requested_at':now,'origin':'scheduled_pause',
            'reason':'Scheduled comparison pause; waiting for manual resume'})
    atomic_json(marker,{'applied':True,'scheduled_for_unix':pause_at,'applied_at_unix':now,
        'requires_manual_resume':True})
    return True


def manual_control(out,action,pause_at,now):
    if action=='resume':
        # If the machine slept across the deadline, explicitly acknowledge it first.
        apply_scheduled_pause(out,pause_at,now)
    atomic_json(out/'control.json',{'action':'run' if action=='resume' else action,
        'requested_at':now,'origin':'manual','reason':'Manual '+action})


def fixture_jobs(config,teams,fixture):
    """Each cycle of 19 fixtures covers all 38 teams, independent of restarts."""
    size=len(teams)//2
    order=list(range(len(teams)));rng=random.Random(config['seed']+fixture//size*1000003);rng.shuffle(order)
    offset=(fixture%size)*2
    selected=[teams[order[offset]],teams[order[offset+1]]]
    rng=random.Random(config['seed']*100003+fixture)
    seed=[rng.randrange(65536) for _ in range(4)]
    labels=list(config['models']);jobs=[]
    for a,b in itertools.combinations(labels,2):
        pair=a+'__'+b
        for leg,(models,indices) in enumerate([([a,b],[0,1]),([b,a],[1,0]),([a,b],[1,0]),([b,a],[0,1])]):
            jobs.append({'job_id':f'{fixture}:{pair}:{leg}','fixture':fixture,'pair':pair,'leg':leg,
                'model_a':a,'model_b':b,'models':models,'teams':[selected[i] for i in indices],
                'seed':seed,'policy_seed':config['seed']*10000000+fixture*100+leg})
    return jobs


class Ledger:
    def __init__(self,path):
        self.db=sqlite3.connect(path)
        self.db.execute('PRAGMA journal_mode=WAL');self.db.execute('PRAGMA synchronous=FULL')
        self.db.execute('CREATE TABLE IF NOT EXISTS games(job_id TEXT PRIMARY KEY,fixture INTEGER,pair TEXT,leg INTEGER,score REAL,status TEXT,retries INTEGER,requests INTEGER,record TEXT)')
        self.db.execute('CREATE TABLE IF NOT EXISTS attempts(job_id TEXT PRIMARY KEY,count INTEGER NOT NULL)')
        self.db.execute('CREATE TABLE IF NOT EXISTS meta(key TEXT PRIMARY KEY,value TEXT)')
        self.db.commit()

    def cursor(self):
        row=self.db.execute("SELECT value FROM meta WHERE key='fixture'").fetchone()
        return int(row[0]) if row else 0

    def advance(self,fixture):
        self.db.execute("INSERT OR REPLACE INTO meta VALUES('fixture',?)",(str(fixture),));self.db.commit()

    def finished(self,job_id):return self.db.execute('SELECT 1 FROM games WHERE job_id=?',(job_id,)).fetchone() is not None

    def record(self,job,state):
        row={k:job[k] for k in ['job_id','fixture','pair','leg','model_a','model_b','models','seed']}
        row['teams']=[t['id'] for t in job['teams']]
        row.update({k:state.get(k) for k in ['winner','score','requests','retries','status','reason','statistics']})
        self.db.execute('INSERT OR REPLACE INTO games VALUES(?,?,?,?,?,?,?,?,?)',
            (job['job_id'],job['fixture'],job['pair'],job['leg'],state.get('score'),state['status'],state.get('retries',0),state.get('requests',0),json.dumps(row)))
        self.db.commit()

    def failure(self,job,reason):
        row=self.db.execute('SELECT count FROM attempts WHERE job_id=?',(job['job_id'],)).fetchone()
        attempts=(row[0] if row else 0)+1
        self.db.execute('INSERT OR REPLACE INTO attempts VALUES(?,?)',(job['job_id'],attempts));self.db.commit()
        if attempts>=3:self.record(job,{'status':'error','score':None,'reason':reason,'retries':0,'requests':0})
        return attempts

    def summary(self):
        total=self.db.execute('SELECT COUNT(*),SUM(status="complete"),SUM(status="error"),COALESCE(SUM(retries),0),COALESCE(SUM(requests),0) FROM games').fetchone()
        pairs={}
        query='''SELECT pair,COUNT(*),SUM(s),SUM(s*s),SUM(w),SUM(l),SUM(d) FROM
          (SELECT pair,fixture,SUM(score)/4.0 s,SUM(score=1) w,SUM(score=0) l,SUM(score=.5) d
           FROM games WHERE status='complete' GROUP BY pair,fixture HAVING COUNT(*)=4)
          GROUP BY pair'''
        for pair,n,s,ss,w,l,d in self.db.execute(query):
            mean=s/n
            se=math.sqrt(max(0,(ss-s*s/n)/(n-1))/n) if n>1 else None
            pairs[pair]={'complete_fixtures':n,'games':4*n,'wins':w,'losses':l,'draws':d,'score':mean,
                'fixture_cluster_approx_95_interval':[max(0,mean-1.96*se),min(1,mean+1.96*se)] if se is not None else [0,1]}
        return {'recorded_games':total[0],'completed_games':total[1] or 0,'error_games':total[2] or 0,
            'unscored_games':total[0]-(total[1] or 0),
            'public_unavailable_choice_retries':total[3],'completed_game_requests':total[4],
            'fixture_cursor':self.cursor(),'pairwise':pairs}

    def close(self):
        self.db.execute('PRAGMA wal_checkpoint(TRUNCATE)');self.db.close()


class SuspendBatch(Exception):pass
class StopRequested(Exception):pass


class Comparison:
    def __init__(self,config):
        import torch
        from .resources import apply_limits,ResourceMonitor,DutyCycle
        from .model4 import Policy4
        from .model5 import Policy5
        self.t=torch;self.config=config;self.out=(ROOT/config['run_directory']).resolve()
        self.out.relative_to(ROOT/'artifacts');self.out.mkdir(parents=True,exist_ok=True)
        import msvcrt
        self.lock=(self.out/'run.lock').open('a+b');self.lock.seek(0);msvcrt.locking(self.lock.fileno(),msvcrt.LK_NBLCK,1)
        self.workers=[];self.closed=False;self.started=time.monotonic();self.last_status=0;self.last_report=0
        self.phase='initializing';self.active_games=0;self.current_requests=0;self.new_completed=0
        self.job=apply_limits(config['resources']);torch.set_num_threads(config['resources']['torch_threads']);torch.set_num_interop_threads(1)
        if not torch.cuda.is_available():raise RuntimeError('CUDA is required')
        torch.cuda.set_per_process_memory_fraction(config['resources']['torch_vram_gib']*1024**3/torch.cuda.get_device_properties(0).total_memory)
        self.device='cuda';self.monitor=ResourceMonitor(config['resources'],ROOT);self.monitor.start()
        self.duty=DutyCycle(config['resources']['gpu_work_duty_fraction'])
        self.verify_manifest()
        self.models={};self.encodings={};self.weight_versions={}
        for label,entry in config['models'].items():
            saved=torch.load(ROOT/entry['path'],map_location=self.device,weights_only=False)
            self.encodings[label]=entry['encoding']
            model=(Policy4 if entry['encoding']=='stage4' else Policy5)(saved['config']['model']).to(self.device).eval()
            model.load_state_dict(saved['policy']);model.requires_grad_(False);self.models[label]=model
            self.weight_versions[label]={k:p._version for k,p in model.named_parameters()}
            del saved
        self.teams=json.loads((ROOT/config['corpus_path']).read_text())[config['split']]
        if len(self.teams)%2 or len(self.teams)<2:raise ValueError('An even, nonempty team pool is required')
        self.ledger=Ledger(self.out/'results.sqlite3');self.cached=self.ledger.summary();self.initial_completed=self.cached['completed_games']
        self.verify_awake=ctypes.windll.kernel32.SetThreadExecutionState
        if not self.verify_awake(0x80000000|0x00000001):raise RuntimeError('Could not keep the comparison awake')
        signal.signal(signal.SIGTERM,lambda *_:manual_control(self.out,'stop',config['pause_at_unix'],time.time()))
        signal.signal(signal.SIGINT,lambda *_:manual_control(self.out,'stop',config['pause_at_unix'],time.time()))

    def verify_manifest(self):
        cfg=self.config
        for label,entry in cfg['models'].items():
            if digest(ROOT/entry['path'])!=entry['sha256']:raise RuntimeError('Frozen checkpoint fingerprint mismatch: '+label)
        if digest(ROOT/cfg['corpus_path'])!=cfg['corpus_sha256']:raise RuntimeError('Corpus fingerprint mismatch')
        for name,value in cfg['source_sha256'].items():
            if digest(ROOT/name)!=value:raise RuntimeError('Implementation fingerprint mismatch: '+name)
        manifest={'config':cfg,'frozen_weights':True,'optimizer_present':False,
            'design':'Round robin; four legs per pair, both team assignments and seats; shared engine seeds; deterministic per-game policy sampling',
            'team_pool':'38 held-out test teams; first comparative evaluation consumes this holdout',
            'limitations':['Frozen stochastic policy evaluation, not live-client search strength or ladder Elo.',
                'Teams are reused. Fixture-cluster intervals describe this fixed pool, not all possible teams.',
                'Progress intervals are descriptive; no sequential significance claim or automatic promotion.']}
        old=read_json(self.out/'manifest.json',None)
        if old is not None and old!=manifest:raise RuntimeError('Comparison manifest mismatch; choose a separate run')
        atomic_json(self.out/'manifest.json',manifest)

    def report(self,force=False):
        if not force and time.monotonic()-self.last_report<30:return
        self.last_report=time.monotonic();self.cached=self.ledger.summary()
        report={**self.cached,'updated_at_unix':time.time(),'state':self.phase,'frozen_weights':True,
            'split':self.config['split'],'scheduled_pause_at_unix':self.config['pause_at_unix'],
            'score_orientation':'Each pair reports wins for the first model in its name; draws count 0.5',
            'balance':'Only completed four-leg fixture groups enter pairwise scores; incomplete groups remain saved',
            'statistics':'Approximate 95% intervals cluster the four legs per fixture; team reuse and repeated inspection limit interpretation'}
        atomic_json(self.out/'report.json',report)
        rows=['# Frozen three-checkpoint comparison','',f'State: {self.phase}. Completed games: {report["completed_games"]:,}. Errors: {report["error_games"]:,}.',
            '', '| Pair (first model score) | Games | W–L–D | Score | Approx. fixture-cluster 95% interval |',
            '|---|---:|---:|---:|---:|']
        for pair,r in report['pairwise'].items():
            lo,hi=r['fixture_cluster_approx_95_interval']
            rows.append(f'| {pair} | {r["games"]:,} | {r["wins"]}–{r["losses"]}–{r["draws"]} | {r["score"]:.1%} | {lo:.1%}–{hi:.1%} |')
        rows.extend(['','All model weights are frozen. Test teams are reused; these intervals do not establish general ladder strength. No automatic model promotion.',
            'The scheduled pause requires a manual resume. Saved results are durable; interrupted games are replayed deterministically after resumption.'])
        (self.out/'report.md').write_text('\n'.join(rows)+'\n',encoding='utf-8')

    def status(self,state,reason=None,force=False):
        self.phase=state;self.reason=reason
        if not force and time.monotonic()-self.last_status<2:return
        self.last_status=time.monotonic()
        payload={'pid':os.getpid(),'state':state,'reason':reason,'updated_at_unix':time.time(),
            'scheduled_pause_at_unix':self.config['pause_at_unix'],'scheduled_pause_applied':read_json(self.out/'scheduled-pause.json',{}).get('applied',False),
            'requires_manual_resume':control(self.out).get('action')=='pause','active_parallel_games':self.active_games,
            'simulator_processes':len(self.workers),'session_completed_games':self.new_completed,
            'session_requests':self.current_requests,'summary':self.cached,'resources':self.monitor.latest,
            'effective_windows_limits':self.job.verified,'guardrails':self.config['resources'],
            'external_battles_enabled':False,'optimizer_updates':0,'model_weights_frozen':True,
            'progress_semantics':'Completed games are committed individually; summary refreshes at most every 30 seconds'}
        try:atomic_json(self.out/'status.json',payload,timeout=.5)
        except OSError:atomic_json(self.out/'status-fallback.json',payload,timeout=.5)

    def controls(self):
        apply_scheduled_pause(self.out,self.config['pause_at_unix'],time.time())
        current=control(self.out)
        if current.get('action')=='stop':raise StopRequested()
        if current.get('action')=='pause' or self.monitor.reason:raise SuspendBatch()
        self.status('comparing')

    def close_workers(self):
        for w in self.workers:w.close()
        self.workers=[];self.active_games=0

    def wait_if_paused(self):
        try:self.controls();return
        except SuspendBatch:pass
        self.close_workers();self.t.cuda.empty_cache()
        self.phase='paused';self.report(force=True)
        while True:
            apply_scheduled_pause(self.out,self.config['pause_at_unix'],time.time())
            current=control(self.out)
            if current.get('action')=='stop':raise StopRequested()
            if current.get('action')=='run' and not self.monitor.reason:return
            manual=current.get('action')=='pause'
            self.status('paused' if manual else 'paused_resource',current.get('reason','Manual pause') if manual else self.monitor.reason,force=True)
            time.sleep(1)

    def start_workers(self):
        import psutil
        from .bridge import Bridge
        self.close_workers()
        headroom=psutil.virtual_memory().available/1024**3-self.config['resources']['min_system_available_gib']-1
        count=max(1,min(self.config['parallel_games'],int(headroom/.35)))
        self.workers=[Bridge(self.config['node'],ROOT,self.out/f'simulator-{i}.log',script='tools/stage5_bridge.cjs') for i in range(count)]

    def run_batch(self,jobs):
        from .stage4 import packed3
        t=self.t;states=[]
        for i,job in enumerate(jobs):
            old=[s for s,m in zip(('p1','p2'),job['models']) if self.encodings[m]=='stage4']
            self.workers[i].send({'type':'start','teams':[x['packed'] for x in job['teams']],'seed':job['seed'],'baseline_seats':old})
            states.append({'done':False,'requests':0,'retries':0,'hidden':{s:t.zeros(1,self.models[m].hidden,device=self.device) for s,m in zip(('p1','p2'),job['models'])},
                'before':{},'counts':{'p1':0,'p2':0},'statistics':{s:{'preview':None,'move_requests':0,'hard_switch_orders':0,'pivot_orders':0} for s in ('p1','p2')}})
        while not all(s['done'] for s in states):
            self.controls();self.active_games=sum(not s['done'] for s in states);groups={}
            for i,state in enumerate(states):
                if state['done']:continue
                msg=self.workers[i].receive()
                if msg['type']=='end':
                    a_seat='p1' if jobs[i]['models'][0]==jobs[i]['model_a'] else 'p2'
                    winner=msg['winner'];state.update(done=True,winner=winner,score=.5 if winner is None else float(winner==('Learner1' if a_seat=='p1' else 'Learner2')),status='complete')
                    self.ledger.record(jobs[i],state);self.new_completed+=1;self.report();continue
                if msg['type']=='choice_unavailable':
                    seat=msg['seat'];state['retries']+=1
                    # The engine supplies a corrected player request after the error.
                    # Rejected orders must not advance recurrent memory twice.
                    if seat in state['before']:state['hidden'][seat]=state['before'][seat]
                    if state['retries']>16:raise RuntimeError('Repeated unavailable orders in '+jobs[i]['job_id'])
                    continue
                if msg['type']!='request':raise RuntimeError(str(msg))
                state['requests']+=1;self.current_requests+=1
                if state['requests']>self.config['max_requests_per_game']:
                    state.update(done=True,status='truncated',score=None,reason='Request safety ceiling')
                    self.ledger.record(jobs[i],state);continue
                seat=msg['seat'];label=jobs[i]['models'][0 if seat=='p1' else 1]
                groups.setdefault(label,[]).append((i,msg))
            for label,group in groups.items():
                self.controls();began=time.monotonic()
                views=[m['baseline4'] if self.encodings[label]=='stage4' else m for _,m in group]
                obs,actions,mask,classes=packed3(t,views,self.device)
                hidden=t.cat([states[i]['hidden'][m['seat']] for i,m in group])
                with t.inference_mode():dist,_,next_hidden=self.models[label].forward_batch(obs,actions,hidden,mask,classes)
                for j,(i,msg) in enumerate(group):
                    state=states[i];seat=msg['seat'];state['counts'][seat]+=1
                    generator=t.Generator(device=self.device).manual_seed(jobs[i]['policy_seed']+(0 if label==jobs[i]['model_a'] else 1000000007)+state['counts'][seat]*1009)
                    index=int(t.multinomial(dist.probs[j],1,generator=generator))
                    state['before'][seat]=state['hidden'][seat];state['hidden'][seat]=next_hidden[j:j+1]
                    info=state['statistics'][seat];order=msg['choices'][index]
                    if msg['phase']=='preview':info['preview']=order
                    if msg['phase']=='move':
                        info['move_requests']+=1;parts=order.split(', ')
                        info['hard_switch_orders']+=int(any(x.startswith('switch ') for x in parts))
                        info['pivot_orders']+=int(msg.get('tactical',[{}]*len(msg['choices']))[index].get('pivots',0)>0)
                    self.workers[i].send({'type':'choose','seat':seat,'id':msg['id'],'index':index})
                self.duty.finish(began)

    def verify_frozen(self):
        for label,model in self.models.items():
            if any(p.requires_grad or p._version!=self.weight_versions[label][name] for name,p in model.named_parameters()):
                raise RuntimeError('Frozen model modified: '+label)

    def run(self,batches=0):
        finished_batches=0;consecutive=0
        try:
            self.status('initializing',force=True);self.report(force=True)
            while True:
                self.wait_if_paused()
                if not self.workers:self.start_workers()
                fixture=self.ledger.cursor();jobs=fixture_jobs(self.config,self.teams,fixture)
                pending=[j for j in jobs if not self.ledger.finished(j['job_id'])]
                if not pending:self.ledger.advance(fixture+1);continue
                batch=pending[:len(self.workers)]
                try:self.run_batch(batch);consecutive=0
                except SuspendBatch:
                    self.wait_if_paused();continue
                except (RuntimeError,TimeoutError,BrokenPipeError) as exc:
                    consecutive+=1
                    for j in batch:
                        if not self.ledger.finished(j['job_id']):self.ledger.failure(j,str(exc))
                    self.close_workers()
                    with (self.out/'events.jsonl').open('a',encoding='utf-8') as stream:
                        stream.write(json.dumps({'time':time.time(),'type':'batch_retry','reason':str(exc),'jobs':[j['job_id'] for j in batch]})+'\n')
                    if consecutive>=3:raise
                    continue
                self.verify_frozen();self.report();self.status('comparing',force=True);finished_batches+=1
                if batches and finished_batches>=batches:
                    self.status('verification_complete',force=True);return
        except StopRequested:
            self.status('stopped','Manual stop; results remain resumable',force=True)
        except BaseException as exc:
            self.status('failed',str(exc),force=True);raise
        finally:
            self.close_workers();self.report(force=True)
            self.status(self.phase,getattr(self,'reason',None),force=True)
            self.ledger.close();self.monitor.close()
            self.verify_awake(0x80000000);self.lock.close();self.job.close()


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('command',choices=['run','status','pause','resume','stop']);p.add_argument('--config',default=DEFAULT);p.add_argument('--batches',type=int,default=0);a=p.parse_args()
    cfg=json.loads((ROOT/a.config).read_text());out=(ROOT/cfg['run_directory']).resolve();out.relative_to(ROOT/'artifacts')
    if a.command=='status':
        s=latest_status(out/'status.json');s['heartbeat_age_seconds']=round(time.time()-s.get('updated_at_unix',time.time()),1)
        s['supervisor']=read_json(out/'supervisor.json',{});print(json.dumps(s,indent=2));return
    if a.command!='run':manual_control(out,a.command,cfg['pause_at_unix'],time.time());print('Control saved.');return
    Comparison(cfg).run(a.batches)


if __name__=='__main__':
    code=0
    try:main()
    except BaseException:traceback.print_exc();code=1
    sys.stdout.flush();sys.stderr.flush();os._exit(code)
