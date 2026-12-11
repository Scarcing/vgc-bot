"""Local open-sheet BO1-to-BO3 transfer. Checkpoint and pause at an absolute deadline."""
from __future__ import annotations
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import sys
import time
import traceback
import numpy as np
from . import __main__ as base
from .bridge import Bridge
from .model5 import Policy5
from .model6 import Policy6,ENCODING,migrate_stage5
from .stage5 import Stage5,packed3,tactical_indices
from .storage import atomic_json,replace_with_retry,latest_status
from .md_v1_worldcup_runtime import initialize_md,transfer_weights,write_manifest


class WindowPaused(InterruptedError):pass


def set_winner(score,games,maximum=5):
    """First to two wins; safety-cap repeated ties as an unscored draw."""
    for seat in ('p1','p2'):
        if score[seat]>=2:return 'Learner1' if seat=='p1' else 'Learner2'
    return None


class MDV1(Stage5):
    def __init__(self,config):
        git=Path(config['git_executable'])
        if not git.is_file():
            desktop=Path(os.environ['LOCALAPPDATA'])/'GitHubDesktop'
            candidates=sorted(desktop.glob('app-*/resources/app/git/cmd/git.exe'),
                              key=lambda p:p.stat().st_mtime,reverse=True)
            if not candidates:raise RuntimeError('No installed Git executable available for simulator integrity checks')
            git=candidates[0]
        os.environ['PATH']=str(git.parent)+os.pathsep+os.environ.get('PATH','')
        self.workers=[];self.resume_state=None;self.supervised_updates=0
        self.learner_decisions=0;self.sets_completed=0;self.bo1_games=0;self.bo3_games=0
        self.last_evaluation_decisions=0
        self.phase_timings={'rollout_seconds':0.,'update_seconds':0.}
        self.statistics={'preview_choices':0,'move_requests':0,'hard_switch_orders':0,'pivot_move_orders':0}
        initialize_md(self,config)
        atomic_json(base.RUN/'runtime-dependencies.json',{'git_executable':str(git),'node':config['node']})
        t=self.torch
        self.policy=(Policy5 if config['mode']=='cts' else Policy6)(config['model']).cuda()
        self.frozen=(Policy5 if config['mode']=='cts' else Policy6)(config['model']).cuda().eval()
        self.optimizer=t.optim.Adam(self.policy.parameters(),lr=config['training']['learning_rate'])
        source=base.ROOT/config['initial_checkpoint']
        if hashlib.sha256(source.read_bytes()).hexdigest()!=config['initial_checkpoint_sha256']:
            raise RuntimeError('Frozen source checkpoint changed')
        old=t.load(source,map_location='cuda',weights_only=False)
        self.mentor=(Policy5 if config['mode']=='cts' else Policy6)(config['model']).cuda().eval()
        self.mentor.load_state_dict(old['policy']);self.mentor.requires_grad_(False)
        if self.resume_state:
            saved=self.resume_state
            self.policy.load_state_dict(saved['policy']);self.optimizer.load_state_dict(saved['optimizer'])
            for key in ('learner_decisions','sets_completed','bo1_games','bo3_games','last_evaluation_decisions','statistics','phase_timings'):
                setattr(self,key,saved.get(key,getattr(self,key)))
            self.rng.setstate(saved['random']);t.set_rng_state(saved['torch_rng'].cpu())
            t.cuda.set_rng_state_all([r.cpu() for r in saved['cuda_rng']]);self.resume_state=None
        else:
            migration=transfer_weights(self.policy,old['policy'])
            self.optimizer.load_state_dict(old['optimizer'])
            self.rng.setstate(old['random']);t.set_rng_state(old['torch_rng'].cpu())
            t.cuda.set_rng_state_all([r.cpu() for r in old['cuda_rng']])
            migration.update(optimizer='Retained Adam moments and step state',previous_optimizer_imported=True)
            atomic_json(base.RUN/'initialization.json',{'source':str(source),
                'sha256':config['initial_checkpoint_sha256'],'migration':migration,
                'prior_training_decisions':config['lineage']['decisions'],
                'prior_optimizer_updates':config['lineage']['updates'],
                'counters':'New dataset revision uses local counters; cumulative totals are reported separately'})
        self.frozen.load_state_dict(self.policy.state_dict());self.frozen.requires_grad_(False)
        write_manifest(self,ENCODING)
        self.power_api=ctypes.windll.kernel32.SetThreadExecutionState
        if not self.power_api(0x80000000|0x00000001):raise RuntimeError('Could not inhibit automatic sleep')

    def restore(self):
        latest=base.load_json(base.RUN/'latest.json')
        if not latest:return
        path=base.RUN/latest['path'];saved=self.torch.load(path,map_location='cuda',weights_only=False)
        if (saved['encoding'],saved['config_hash'],saved['simulator_commit'])!=(ENCODING,self.config_hash,self.source_commit):
            raise RuntimeError('Checkpoint/config/encoding/simulator mismatch')
        self.resume_state=saved
        for key in ('games','decisions','updates','failures','evaluation_count'):setattr(self,key,saved[key])
        self.last_evaluation=saved.get('last_evaluation');self.unavailable_choices=saved.get('unavailable_choices',0)
        self.expected_corpus_hash=saved.get('corpus_sha256');self.last_checkpoint=str(path)

    def checkpoint(self):
        if not isinstance(getattr(self,'policy',None),(Policy5,Policy6)):return
        path=base.RUN/f'checkpoint-{self.games:08d}-{self.updates:08d}.pt';temporary=path.with_suffix('.pt.tmp')
        payload={'encoding':ENCODING,'config':self.config,'config_hash':self.config_hash,'simulator_commit':self.source_commit,
                 'policy':self.policy.state_dict(),'optimizer':self.optimizer.state_dict(),'random':self.rng.getstate(),
                 'torch_rng':self.torch.get_rng_state(),'cuda_rng':self.torch.cuda.get_rng_state_all(),
                 'corpus_sha256':getattr(self,'corpus_hash',None)}
        for key in ('games','decisions','updates','failures','evaluation_count','last_evaluation','unavailable_choices',
                    'learner_decisions','sets_completed','bo1_games','bo3_games','last_evaluation_decisions','statistics','phase_timings'):
            payload[key]=getattr(self,key)
        self.torch.save(payload,temporary);replace_with_retry(temporary,path)
        self.last_checkpoint=str(path);self.last_checkpoint_decisions=self.decisions
        atomic_json(base.RUN/'latest.json',{'path':path.name})
        for old in sorted(base.RUN.glob('checkpoint-*.pt'),key=lambda p:p.stat().st_mtime,reverse=True)[self.config['resources']['checkpoint_keep']:]:
            try:old.unlink()
            except PermissionError:pass

    def publish_status(self,payload):
        window=base.load_json(base.RUN/'window.json',{})
        payload.update(encoding=ENCODING,external_battles_enabled=False,baseline_checkpoint=self.config['initial_checkpoint'],
            baseline_sha256=self.config['initial_checkpoint_sha256'],sets_completed=self.sets_completed,
            bo1_games=self.bo1_games,bo3_games=self.bo3_games,learner_decisions=self.learner_decisions,
            statistics=self.statistics,phase_timings=self.phase_timings,active_parallel_battles=len(self.workers),
            training_window_end_unix=window.get('pause_at_unix'),training_window_end_hkt=window.get('pause_at_hkt'),
            curriculum_phase='md_v1_'+self.config['mode']+'_'+self.config['battle_mode'],
            playing_strength='M-D v1 feasibility prototype; not promoted or ladder validated',
            checkpoint_semantics='Policy, optimizer and RNG retained; incomplete rollout discarded on restart',
            decision_count_semantics='Aggregate actor requests, including opponents; evaluation excluded')
        payload.update(dataset_revision='world-cup-20261209',
            prior_training_decisions=self.config['lineage']['decisions'],
            cumulative_training_decisions=self.config['lineage']['decisions']+self.decisions,
            cumulative_optimizer_updates=self.config['lineage']['updates']+self.updates,
            training_team_mix=self.config['training_team_mix'],
            world_cup_split={'train':291,'validation':40,'test':80},
            final_test_used_for_training=False,final_test_used_for_checkpoint_selection=False)
        base.Pipeline.publish_status(self,payload)

    def controls(self,phase='training'):
        while True:
            window=base.load_json(base.RUN/'window.json',{})
            deadline=float(window.get('pause_at_unix',0))
            if self.decisions>=self.config['pilot_training_decisions']:
                self.checkpoint()
                atomic_json(base.CONTROL,{'action':'pause','origin':'pilot_budget','requested_at':time.time()})
                raise WindowPaused('Feasibility decision budget reached; saved for manual continuation')
            if time.time()>=deadline:
                self.checkpoint()
                atomic_json(base.CONTROL,{'action':'pause','origin':'authorized_deadline','requested_at':time.time()})
                raise WindowPaused('Paused at the authorized deadline; checkpoint is ready for manual continuation')
            action=base.read_control()
            if action=='stop':raise InterruptedError('User stop')
            if action!='pause' and not self.monitor.reason:break
            if not getattr(self,'was_paused',False):self.checkpoint();self.torch.cuda.empty_cache()
            self.was_paused=True
            self.status('paused_resource' if self.monitor.reason else 'paused',self.monitor.reason or 'User pause',force=True)
            time.sleep(1)
        self.was_paused=False;self.status(phase)

    def start_workers(self):
        for worker in self.workers:worker.close()
        import psutil
        headroom=psutil.virtual_memory().available/1024**3-self.config['resources']['min_system_available_gib']-1.5
        count=max(1,min(self.config['parallel_battles'],int(headroom/.3)))
        self.workers=[Bridge(self.config['node'],base.ROOT,base.RUN/f'simulator-{i}.log',script='tools/md_v1_cts_worldcup_bridge.cjs') for i in range(count)]

    def rollout(self,opponents,pool,evaluate=False,teacher_mode=False,bo3=None,plans=None):
        t=self.torch;states=[]
        bo3=self.config['battle_mode']=='bo3' if bo3 is None else bo3
        def start_game(i,s):
            self.workers[i].send({'type':'start','teams':[x['packed'] for x in s['team_objects']],
                'seed':s['evaluation_seeds'][s['game_number']-1] if s.get('evaluation_seeds') else [self.rng.randrange(65536) for _ in range(4)],'baseline_seats':[],
                'new_set':s['game_number']==1,'match':{'game':s['game_number'],'score':s['score'],'history':s['public_history']}})
            s['game_requests']=0
        for i,opponent in enumerate(opponents):
            plan=plans[i] if plans else None
            teams=plan['teams'] if plan else [dict(x) for x in self.rng.choices(pool,weights=[x.get('sampling_weight',1) for x in pool],k=2)]
            if not plan:
                for team in teams:
                    mons=team['packed'].split(']');self.rng.shuffle(mons);team['packed']=']'.join(mons)
            s={'opponent':opponent,'seat':plan['seat'] if plan else self.rng.choice(['p1','p2']),
               'evaluation_seeds':plan.get('game_seeds') if plan else None,'team_objects':teams,'teams':[x['id'] for x in teams],'done':False,'winner':None,'trainable':True,
               'histories':{'p1':[],'p2':[]},'hidden':{seat:t.zeros(1,self.policy.hidden,device=self.device) for seat in ('p1','p2')},
               'score':{'p1':0,'p2':0},'game_number':1,'public_history':[],'turn_offset':0,'last_turn':0,'games_played':0,'bo3':bo3}
            states.append(s);start_game(i,s)
        while not all(s['done'] for s in states):
            self.controls('evaluating' if evaluate else 'training');groups={}
            for i,s in enumerate(states):
                if s['done']:continue
                msg=self.workers[i].receive()
                if msg['type']=='choice_unavailable':
                    self.unavailable_choices+=1;s['histories']={'p1':[],'p2':[]};s['trainable']=False;continue
                if msg['type']=='end':
                    s['games_played']+=1
                    winner='p1' if msg['winner']=='Learner1' else 'p2' if msg['winner']=='Learner2' else None
                    if winner:s['score'][winner]+=1
                    s['public_history'].append({'winner':winner,'views':msg.get('public_summary',{})})
                    s['winner']=set_winner(s['score'],s['games_played']) if bo3 else msg['winner']
                    if not bo3 or s['winner'] is not None or s['games_played']>=5:s['done']=True
                    else:
                        s['game_number']+=1;s['turn_offset']+=s['last_turn']+1;s['last_turn']=0
                        start_game(i,s)
                    continue
                if msg['type']!='request':raise RuntimeError(str(msg))
                s['game_requests']+=1;s['last_turn']=max(s['last_turn'],msg['turn'])
                if s['game_requests']>self.config['max_requests_per_game']:raise RuntimeError('Game request ceiling; discard set batch')
                learner=s['opponent']=='self' or msg['seat']==s['seat']
                role='learner' if learner else s['opponent']
                groups.setdefault(role,[]).append((i,msg,learner))
            for role,group in groups.items():
                messages=[m for _,m,_ in group]
                obs,actions,mask,classes=packed3(t,messages,self.device)
                hidden=t.cat([states[i]['hidden'][m['seat']] for i,m,_ in group])
                model=self.policy if role=='learner' else self.mentor if role=='baseline_mc' else self.frozen
                began=time.monotonic()
                with t.no_grad():
                    dist,values,new_hidden=model.forward_batch(obs,actions,hidden,mask,classes)
                    chosen=dist.sample();indices=chosen.cpu().tolist();logps=dist.log_prob(chosen).cpu().tolist()
                    old_values=values.cpu().tolist();old_hidden=hidden.cpu().tolist()
                self.duty.finish(began)
                for j,(i,msg,learner) in enumerate(group):
                    s=states[i];seat=msg['seat'];index=indices[j];s['hidden'][seat]=new_hidden[j:j+1]
                    if learner and not evaluate and s['trainable']:
                        self.learner_decisions+=1
                        s['histories'][seat].append({'observation':np.asarray(msg['observation'],dtype=np.float32),
                            'actions':np.asarray(msg['actions'],dtype=np.float32),'action_classes':msg['action_classes'],
                            'index':index,'logp':logps[j],'value':old_values[j],'hidden':old_hidden[j],
                            'turn':s['turn_offset']+msg['turn'],'potential':0.,
                            'teacher':None})
                        self.statistics['preview_choices' if msg['phase']=='preview' else 'move_requests']+=1
                        if msg['phase']=='move':
                            self.statistics['hard_switch_orders']+=int(msg['tactical'][index]['switches']>0)
                            self.statistics['pivot_move_orders']+=int(msg['tactical'][index]['pivots']>0)
                    self.send_choice(i,msg,index,evaluate)
        return states

    def evaluate(self):
        import shutil
        t=self.torch;rng=self.rng.getstate();cpu=t.get_rng_state();gpu=t.cuda.get_rng_state_all()
        try:
            self.rng.seed(self.config['evaluation_seed']);t.manual_seed(self.config['evaluation_seed'])
            schedule=base.load_json(base.ROOT/self.config['validation_schedule'])
            if schedule['split']!='validation':raise RuntimeError('Routine evaluation must never load final-test fixtures')
            teams={x['id']:x for x in self.corpus['validation']};plans=[]
            for row in schedule['fixtures']:
                plans.append({'teams':[teams[k] for k in row['teams']],'seat':row['seat'],'game_seeds':row['game_seeds']})
            rows=[]
            for start in range(0,len(plans),len(self.workers)):
                chunk=plans[start:start+len(self.workers)]
                rows.extend(self.rollout(['baseline_mc']*len(chunk),self.corpus['validation'],True,bo3=False,plans=chunk))
            wins=sum(s['winner']==('Learner1' if s['seat']=='p1' else 'Learner2') for s in rows)
            draws=sum(s['winner'] is None for s in rows)
            result={'training_decisions':self.decisions,'cumulative_training_decisions':self.config['lineage']['decisions']+self.decisions,
                'sets':len(rows),'wins':wins,'draws':draws,'set_score':(wins+.5*draws)/len(rows),'battle_games':len(rows),
                'opponent':'Frozen M-D v1-cts checkpoint from before World Cup continuation',
                'pool':'40 World Cup validation teams; fixed four-leg team/seat-balanced schedule',
                'final_test_teams_used':0,'interpretation':'Development validation only; final 80-team holdout remains reserved'}
            self.last_evaluation=result;self.last_evaluation_decisions=self.decisions;self.evaluation_count+=1
            self.validation_games+=len(rows);atomic_json(base.RUN/'validation-latest.json',result)
            self.metric({'type':'evaluation',**result})
            best=base.load_json(base.RUN/'best-validation.json',{'set_score':-1})
            if result['set_score']>best['set_score']:
                temporary=base.RUN/'best-validation.pt.tmp'
                shutil.copy2(self.last_checkpoint,temporary);replace_with_retry(temporary,base.RUN/'best-validation.pt')
                atomic_json(base.RUN/'best-validation.json',result)
        finally:self.rng.setstate(rng);t.set_rng_state(cpu);t.cuda.set_rng_state_all(gpu)

    def run(self,batches=0,validate=False):
        try:
            self.prepare_corpus();self.checkpoint();self.controls('initializing');self.start_workers()
            failures=0;completed=0
            while True:
                self.controls();snapshots=sorted(base.RUN.glob('league-*.pt'))
                if snapshots:self.frozen.load_state_dict(self.torch.load(self.rng.choice(snapshots),map_location=self.device,weights_only=True))
                opponents=self.rng.choices(['self','historical','baseline_mc'],weights=[.5,.3,.2],k=len(self.workers))
                began=time.monotonic()
                try:states=self.rollout(opponents,self.corpus['train'])
                except (RuntimeError,TimeoutError,BrokenPipeError) as exc:
                    self.failures+=1;failures+=1;self.metric({'type':'discarded_set_batch','reason':str(exc)})
                    if failures>=3:raise
                    self.start_workers();continue
                self.phase_timings['rollout_seconds']+=time.monotonic()-began;failures=0
                began=time.monotonic();self.update_batch(states)
                self.phase_timings['update_seconds']+=time.monotonic()-began
                old_games=self.games;self.games+=sum(s['games_played'] for s in states)
                self.sets_completed+=sum(s['bo3'] for s in states)
                self.bo1_games+=sum(s['games_played'] for s in states if not s['bo3'])
                self.bo3_games+=sum(s['games_played'] for s in states if s['bo3'])
                self.metric({'type':'training_batch','games':self.games,'sets':self.sets_completed,
                             'decisions':self.decisions,'updates':self.updates,'loss':self.last_loss})
                if old_games//self.config['training']['snapshot_every_games']<self.games//self.config['training']['snapshot_every_games']:self.snapshot()
                if self.decisions-self.last_checkpoint_decisions>=self.config['checkpoint_every_decisions']:self.checkpoint()
                if self.decisions-self.last_evaluation_decisions>=self.config['evaluation_every_decisions']:
                    self.checkpoint();self.evaluate();self.checkpoint()
                self.status('training',force=True);completed+=1
                if completed%8==0:print(f'Games {self.games}; BO3 sets {self.sets_completed}; decisions {self.decisions}; updates {self.updates}; loss {self.last_loss:.4f}',flush=True)
                if batches and completed>=batches:
                    self.checkpoint();self.status('pilot_complete','Bounded verification complete',force=True);return
        except WindowPaused as exc:self.checkpoint();self.status('paused_budget' if self.decisions>=self.config['pilot_training_decisions'] else 'paused_deadline',str(exc),force=True)
        except InterruptedError as exc:self.checkpoint();self.status('stopped',str(exc),force=True)
        except BaseException as exc:
            try:self.checkpoint();self.status('failed',str(exc),force=True)
            except Exception:traceback.print_exc()
            raise
        finally:
            for worker in self.workers:worker.close()
            self.monitor.close();self.lock_file.close();self.job.close()
            if hasattr(self,'power_api'):self.power_api(0x80000000)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('command',choices=['run','status','pause','resume','stop'])
    p.add_argument('--config',default='configs/md-v1-cts-worldcup-20261209.json');p.add_argument('--batches',type=int,default=0);a=p.parse_args()
    global ENCODING
    config=base.load_json(base.ROOT/a.config);ENCODING=config['encoding'];base.RUN=(base.ROOT/config['run_directory']).resolve();base.RUN.relative_to(base.ROOT)
    base.CONTROL,base.STATUS=base.RUN/'control.json',base.RUN/'status.json'
    if a.command=='status':
        state=latest_status(base.STATUS);state['heartbeat_age_seconds']=round(time.time()-state.get('updated_at_unix',time.time()),1)
        print(json.dumps(state,indent=2));return
    if a.command!='run':
        if a.command=='resume' and time.time()>=base.load_json(base.RUN/'window.json',{}).get('pause_at_unix',0):
            raise RuntimeError('Authorized window has expired; supply a newly authorized deadline through md-v1.ps1')
        atomic_json(base.CONTROL,{'action':'run' if a.command=='resume' else a.command,'origin':'user','requested_at':time.time()});return
    if base.read_control()!='run':raise RuntimeError('Training is paused; start or resume explicitly')
    MDV1(config).run(a.batches)


if __name__=='__main__':
    code=0
    try:main()
    except BaseException:traceback.print_exc();code=1
    sys.stdout.flush();sys.stderr.flush()
    if 'torch' in sys.modules:os._exit(code)
    sys.exit(code)
