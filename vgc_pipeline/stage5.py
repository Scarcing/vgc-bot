"""Bounded stage-five preview/attention PPO development trainer, no external battles."""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import signal
import sys
import time
import traceback

import numpy as np
from . import __main__ as base
from .stage2 import Stage2,packed_inputs,teacher_indices
from .bridge import Bridge
from .model import Policy
from .model3 import Policy3,gae_trajectory
from .model4 import Policy4
from .model5 import Policy5,migrate_stage4
from .curriculum5 import Curriculum5
from .storage import atomic_json,replace_with_retry,latest_status

ENCODING='cts-v5-corrected-typed168-beliefs72-move64-preview-outcomes-v1'


class WindowComplete(InterruptedError):pass


def tactical_indices(msg):
    scores=[x['score'] for x in msg['teacher_v5']];best=max(scores)
    return [i for i,x in enumerate(scores) if math.isclose(x,best,abs_tol=1e-7)]


def packed3(t,messages,device):
    obs,actions,mask=packed_inputs(t,messages,device)
    classes=np.zeros(mask.shape,dtype=np.int64)
    for i,m in enumerate(messages):classes[i,:len(m['action_classes'])]=m['action_classes']
    return obs,actions,mask,t.as_tensor(classes,device=device)


class Stage5(Curriculum5,Stage2):
    def __init__(self,config):
        # Scheduled tasks do not inherit the desktop app's bundled Git PATH.
        git=Path(config['git_executable'])
        if not git.is_file():raise RuntimeError('Configured simulator-version Git executable is missing')
        os.environ['PATH']=str(git.parent)+os.pathsep+os.environ.get('PATH','')
        self.workers=[];self.supervised_updates=0;self.resume_state=None
        self.curriculum_counts={};self.preview_updates=0;self.preview_teacher_games=0;self.preview_generation=0;self.last_preview_refresh=0;self.preview_data=[];self.last_preview_loss=None
        self.statistics={'move_requests':0,'hard_switch_orders':0,'pivot_move_orders':0,'switch_opportunities':0,'switch_opportunities_taken':0}
        self.deadline=getattr(base,'STAGE5_DEADLINE',time.time()+config['maximum_session_seconds'])
        self.learner_decisions=0;self.league_scores={};self.phase_timings={'rollout_seconds':0.,'update_seconds':0.}
        base.Pipeline.__init__(self,config)
        t=self.torch
        self.policy=Policy5(config['model']).cuda()
        self.frozen=Policy5(config['model']).cuda().eval()
        self.optimizer=t.optim.Adam(self.policy.parameters(),lr=config['training']['learning_rate'])
        source=base.ROOT/config['initial_checkpoint']
        if hashlib.sha256(source.read_bytes()).hexdigest()!=config['initial_checkpoint_sha256']:
            raise RuntimeError('Frozen source checkpoint changed')
        old=t.load(source,map_location='cuda',weights_only=False)
        self.mentor=Policy4(old['config']['model']).cuda().eval();self.mentor.load_state_dict(old['policy']);self.mentor.requires_grad_(False)
        if self.resume_state:
            saved=self.resume_state;self.policy.load_state_dict(saved['policy']);self.optimizer.load_state_dict(saved['optimizer'])
            self.statistics=saved.get('statistics',self.statistics)
            self.learner_decisions=saved.get('learner_decisions',0);self.league_scores=saved.get('league_scores',{})
            self.rng.setstate(saved['random']);t.set_rng_state(saved['torch_rng'].cpu());t.cuda.set_rng_state_all([r.cpu() for r in saved['cuda_rng']])
            for key in ('curriculum_counts','preview_updates','preview_teacher_games','preview_generation','last_preview_refresh'):setattr(self,key,saved.get(key,getattr(self,key)))
            del self.resume_state
        else:
            migration=migrate_stage4(self.policy,old['policy'])
            atomic_json(base.RUN/'initialization.json',{'source':str(source),'sha256':config['initial_checkpoint_sha256'],
                'migration':migration,'baseline_role':'Immutable stage-four model with its original encoder'})
        self.prepare_preview_data()
        self.frozen.load_state_dict(self.policy.state_dict())
        source_files=['vgc_pipeline/stage5.py','vgc_pipeline/model5.py','vgc_pipeline/curriculum5.py','vgc_pipeline/stage5_supervisor.py',
            'tools/stage5_bridge.cjs','tools/tactics_train5.cjs','tools/features_v5.cjs','tools/features_v2_corrected.cjs','tools/preview_v5.cjs',
            'tools/mechanics_v5.cjs','tools/beliefs_v5.cjs','data/usage/2026-09/priors.json',
            'vgc_pipeline/stage4.py','vgc_pipeline/model4.py','vgc_pipeline/model3.py','tools/tactics_v3.cjs','tools/features_v4.cjs','tools/preview_v4.cjs',
            'vgc_pipeline/__main__.py','vgc_pipeline/stage2.py','vgc_pipeline/resources.py','vgc_pipeline/storage.py','vgc_pipeline/bridge.py',
            'vgc_pipeline/model.py','tools/showdown_bridge.cjs','tools/features_v2.cjs']
        manifest={'encoding':ENCODING,'config_hash':self.config_hash,'simulator_commit':self.source_commit,
            'source_sha256':{p:hashlib.sha256((base.ROOT/p).read_bytes()).hexdigest() for p in source_files}}
        previous=base.load_json(base.RUN/'implementation.json')
        if previous is not None and previous!=manifest:raise RuntimeError('Stage-five implementation changed; explicit migration/new run required')
        atomic_json(base.RUN/'implementation.json',manifest)
        # Keep the machine awake for the explicitly authorized window; allow display sleep.
        import ctypes
        self.power_api=ctypes.windll.kernel32.SetThreadExecutionState
        if not self.power_api(0x80000000|0x00000001):raise RuntimeError('Could not inhibit automatic system sleep')

    def restore(self):
        latest=base.load_json(base.RUN/'latest.json')
        if not latest:return
        path=base.RUN/latest['path'];saved=self.torch.load(path,map_location='cuda',weights_only=False)
        if saved['encoding']!=ENCODING or saved['config_hash']!=self.config_hash or saved['simulator_commit']!=self.source_commit:
            raise RuntimeError('Stage-five checkpoint/config/encoding mismatch')
        self.resume_state=saved
        for key in ('games','decisions','updates','failures','evaluation_count'):setattr(self,key,saved[key])
        self.unavailable_choices=saved.get('unavailable_choices',0);self.last_evaluation=saved.get('last_evaluation')
        self.expected_corpus_hash=saved.get('corpus_sha256');self.last_checkpoint=str(path)

    def checkpoint(self):
        if not hasattr(self,'policy'):return
        path=base.RUN/f'checkpoint-{self.games:08d}-{self.updates:08d}.pt';temporary=path.with_suffix('.pt.tmp')
        self.torch.save({'encoding':ENCODING,'config':self.config,'config_hash':self.config_hash,'simulator_commit':self.source_commit,
            'policy':self.policy.state_dict(),'optimizer':self.optimizer.state_dict(),'games':self.games,'decisions':self.decisions,
            'updates':self.updates,'failures':self.failures,'evaluation_count':self.evaluation_count,'last_evaluation':self.last_evaluation,
            'unavailable_choices':self.unavailable_choices,'random':self.rng.getstate(),'torch_rng':self.torch.get_rng_state(),
            'cuda_rng':self.torch.cuda.get_rng_state_all(),'corpus_sha256':getattr(self,'corpus_hash',None),'statistics':self.statistics,'learner_decisions':self.learner_decisions,'league_scores':self.league_scores,
            **{key:getattr(self,key) for key in ('curriculum_counts','preview_updates','preview_teacher_games','preview_generation','last_preview_refresh')}},temporary)
        replace_with_retry(temporary,path);self.last_checkpoint=str(path);self.last_checkpoint_decisions=self.decisions
        atomic_json(base.RUN/'latest.json',{'path':path.name})
        for old in sorted(base.RUN.glob('checkpoint-*.pt'),reverse=True)[self.config['resources']['checkpoint_keep']:]:
            try:old.unlink()
            except PermissionError:pass

    def publish_status(self,payload):
        payload.update({'parallel_battles':self.config['parallel_battles'],'encoding':ENCODING,
            'active_parallel_battles':len(self.workers),
            'curriculum_phase':'Corrected-input PPO with 40% tactical positions and outcome preview auxiliary',
            'curriculum_games':self.curriculum_counts,'preview_teacher_games':self.preview_teacher_games,
            'preview_teacher_contexts':len(self.preview_data),'preview_optimizer_updates':self.preview_updates,'last_preview_loss':self.last_preview_loss,
            'baseline_checkpoint':self.config['initial_checkpoint'],'baseline_sha256':self.config['initial_checkpoint_sha256'],
            'switch_statistics':self.statistics,'training_window_end_unix':self.deadline,
            'window_hours_remaining':round(max(0,self.deadline-time.time())/3600,2),
            'last_training_update':getattr(self,'last_update',None),
            'learner_decisions':self.learner_decisions,'phase_timings':self.phase_timings,'external_battles_enabled':False,
            'playing_strength':'Experimental stage five; strength requires comparison evaluation','team_source':self.config['corpus_path'],
            'gpu_temperature_enforcement':'Software pause at 78 C, resume 72 C; NVIDIA driver power cap 320 W',
            'decision_count_semantics':'Aggregate local actor requests; includes teacher/frozen opponent decisions; excludes evaluation'})
        base.Pipeline.publish_status(self,payload)

    def controls(self,phase='training'):
        if time.time()>=self.deadline:raise WindowComplete('Bounded stage-five session ended')
        action=base.read_control()
        if action=='stop':raise InterruptedError('Stop requested')
        if action=='pause' or self.monitor.reason:
            self.checkpoint();self.torch.cuda.empty_cache()
            while action=='pause' or self.monitor.reason:
                if time.time()>=self.deadline:raise WindowComplete('Training window ended while paused')
                self.status('paused_resource' if self.monitor.reason else 'paused',self.monitor.reason or 'User pause',force=True)
                time.sleep(1);action=base.read_control()
                if action=='stop':raise InterruptedError('Stop requested while paused')
        self.status(phase)

    def start_workers(self):
        for w in self.workers:w.close()
        import psutil
        # Leave room for CUDA, Python and rollouts as well as the explicit reserve.
        headroom=psutil.virtual_memory().available/1024**3-self.config['resources']['min_system_available_gib']-1
        count=max(1,min(self.config['parallel_battles'],int(headroom/.25)))
        self.workers=[Bridge(self.config['node'],base.ROOT,base.RUN/f'simulator-{i}.log',script='tools/stage5_bridge.cjs') for i in range(count)]
        self.last_resize=time.monotonic()

    def rollout(self,opponents,pool,evaluate=False,teacher_mode=False):
        t=self.torch;states=[]
        for i,opp in enumerate(opponents):
            teams,seat,theme,forced,scenario=self.plan_training_game(pool,evaluate)
            seed=self.next_evaluation_seed if evaluate and hasattr(self,'next_evaluation_seed') else [self.rng.randrange(65536) for _ in range(4)]
            self.workers[i].send({'type':'start','teams':[x['packed'] for x in teams],'seed':seed,'scenario':scenario,
                'baseline_seats':[('p2' if seat=='p1' else 'p1')] if opp=='baseline4' else []})
            states.append({'opponent':opp,'seat':seat,'theme':theme,'forced_preview':forced,'done':False,'winner':None,'requests':0,'trainable':True,
                'histories':{'p1':[],'p2':[]},'hidden':{s:t.zeros(1,self.policy.hidden if opp!='baseline4' or s==seat else self.mentor.hidden,device=self.device) for s in ('p1','p2')},
                'teams':[x['id'] for x in teams],'hard_switches':0,'pivot_moves':0,'moves':0,'opportunities':0,'opportunities_taken':0})
        while not all(s['done'] for s in states):
            self.controls('evaluating' if evaluate else 'teacher_rollout' if teacher_mode else 'training')
            groups={}
            for i,s in enumerate(states):
                if s['done']:continue
                msg=self.workers[i].receive()
                if msg['type']=='choice_unavailable':
                    self.unavailable_choices+=1;s['histories']={'p1':[],'p2':[]};s['trainable']=False;continue
                if msg['type']=='end':s['done']=True;s['winner']=msg['winner'];continue
                if msg['type']!='request':raise RuntimeError(str(msg))
                s['requests']+=1
                if s['requests']>self.config['max_requests_per_game']:raise RuntimeError('Game request ceiling; discard batch')
                learner=teacher_mode or s['opponent']=='self' or msg['seat']==s['seat']
                if learner:role='learner'
                elif s['opponent'] in ('historical','baseline4'):role=s['opponent']
                else:
                    if s['opponent']=='tactical':best=tactical_indices(msg)
                    elif s['opponent']=='random':best=None
                    else:best=teacher_indices(msg,'power' if s['opponent']=='max_power' else 'heuristic')
                    index=self.rng.choice(best) if best else self.rng.randrange(len(msg['choices']))
                    self.send_choice(i,msg,index,evaluate);continue
                groups.setdefault(role,[]).append((i,msg,learner))
            for role,group in groups.items():
                messages=[m for _,m,_ in group];inputs=[m['baseline4'] for m in messages] if role=='baseline4' else messages
                obs,actions,mask,classes=packed3(t,inputs,self.device)
                hidden=t.cat([states[i]['hidden'][m['seat']] for i,m,_ in group])
                model=self.policy if role=='learner' else self.mentor if role=='baseline4' else self.frozen
                began=time.monotonic()
                with t.no_grad():
                    dist,values,new_hidden=model.forward_batch(obs,actions,hidden,mask,classes)
                    chosen=dist.sample()
                    if teacher_mode:chosen=t.tensor([self.rng.choice(tactical_indices(m) or list(range(len(m['choices'])))) for m in messages],device=self.device)
                    indices=chosen.cpu().tolist();logps=dist.log_prob(chosen).cpu().tolist();old_values=values.cpu().tolist();old_hidden=hidden.cpu().tolist()
                self.duty.finish(began)
                for j,(i,msg,learner) in enumerate(group):
                    s=states[i];seat=msg['seat'];index=indices[j];s['hidden'][seat]=new_hidden[j:j+1]
                    forced_preview=msg['phase']=='preview' and seat in s['forced_preview']
                    if forced_preview:index=msg['choices'].index(s['forced_preview'][seat])
                    best=None if msg['phase']=='preview' else tactical_indices(msg)
                    if learner and msg['phase']=='move':
                        chosen_info=msg['tactical'][index];s['moves']+=1;s['hard_switches']+=int(chosen_info['switches']>0);s['pivot_moves']+=int(chosen_info['pivots']>0)
                        best_stay=max((x['score'] for x in msg['tactical'] if x['switches']==0),default=-100)
                        best_switch=max((x['score'] for x in msg['tactical'] if x['switches']>0),default=-100)
                        opportunity=best_switch>best_stay+.12
                        s['opportunities']+=int(opportunity);s['opportunities_taken']+=int(opportunity and chosen_info['switches']>0)
                        if not evaluate:
                            for key,increment in [('move_requests',1),('hard_switch_orders',int(chosen_info['switches']>0)),('pivot_move_orders',int(chosen_info['pivots']>0)),('switch_opportunities',int(opportunity)),('switch_opportunities_taken',int(opportunity and chosen_info['switches']>0))]:self.statistics[key]+=increment
                    if learner and not evaluate and s['trainable'] and not forced_preview:
                        self.learner_decisions+=1
                        s['histories'][seat].append({'observation':np.asarray(msg['observation'],dtype=np.float32),'actions':np.asarray(msg['actions'],dtype=np.float32),'action_classes':msg['action_classes'],
                            'index':index,'logp':logps[j],'value':old_values[j],'hidden':old_hidden[j],'turn':msg['turn'],
                            'potential':msg['potential'],'teacher':best})
                    self.send_choice(i,msg,index,evaluate)
        return states

    def update_batch(self,states,teacher_mode=False):
        t=self.torch;cfg=self.config['training'];segments=[];all_advantages=[]
        for s in states:
            for seat,trajectory in s['histories'].items():
                reward=0 if s['winner'] is None else 1 if s['winner']==('Learner1' if seat=='p1' else 'Learner2') else -1
                gae_trajectory(trajectory,reward,cfg['discount'],cfg['gae_lambda'],cfg['potential_scale'])
                all_advantages.extend(x['advantage'] for x in trajectory)
                for start in range(0,len(trajectory),cfg['sequence_length']):
                    burn=max(0,start-cfg['burn_in']);segments.append((trajectory[burn:start],trajectory[start:start+cfg['sequence_length']]))
        if not segments:return
        mean=float(np.mean(all_advantages));std=max(float(np.std(all_advantages)),1e-3);losses=[];kls=[]
        aux=cfg['teacher_aux_coefficient']*(.25+.75*max(0,1-self.decisions/cfg['teacher_aux_decay_decisions']))
        progress=max(0,min(1,self.decisions/self.config['pilot_training_decisions']))
        lr=cfg['learning_rate']*(.2+.8*.5*(1+math.cos(math.pi*progress)))
        for group in self.optimizer.param_groups:group['lr']=lr
        for epoch in range(cfg['ppo_epochs']):
            self.rng.shuffle(segments)
            for start in range(0,len(segments),cfg['minibatch_sequences']):
                self.controls('teacher_updating' if teacher_mode else 'updating');began=time.monotonic()
                batch=segments[start:start+cfg['minibatch_sequences']];initial=[]
                for burn,block in batch:
                    h=t.tensor((burn or block)[0]['hidden'],device=self.device).unsqueeze(0)
                    with t.no_grad():
                        for step in burn:
                            obs,actions,mask,classes=packed3(t,[step],self.device);_,_,h=self.policy.forward_batch(obs,actions,h,mask,classes)
                    initial.append(h)
                hidden=t.cat(initial);terms=[];batch_kl=[]
                for time_index in range(max(len(b) for _,b in batch)):
                    present=[i for i,(_,b) in enumerate(batch) if time_index<len(b)];steps=[batch[i][1][time_index] for i in present]
                    obs,actions,mask,classes=packed3(t,steps,self.device);indices=t.tensor(present,device=self.device)
                    dist,value,new_hidden=self.policy.forward_batch(obs,actions,hidden.index_select(0,indices),mask,classes)
                    hidden=hidden.index_copy(0,indices,new_hidden)
                    returns=t.tensor([s['return'] for s in steps],device=self.device);old_value=t.tensor([s['value'] for s in steps],device=self.device)
                    teaching=[-dist.logits[j,s['teacher']].mean() for j,s in enumerate(steps) if s['teacher'] is not None]
                    ce=t.stack(teaching).sum() if teaching else value.sum()*0
                    if teacher_mode:terms.append(ce+.1*(value-returns).square().sum());continue
                    old_logp=t.tensor([s['logp'] for s in steps],device=self.device);chosen=t.tensor([s['index'] for s in steps],device=self.device)
                    log_ratio=dist.log_prob(chosen)-old_logp;ratio=log_ratio.exp()
                    advantages=t.tensor([(s['advantage']-mean)/std for s in steps],device=self.device)
                    policy_loss=-t.minimum(ratio*advantages,ratio.clamp(1-cfg['ppo_clip'],1+cfg['ppo_clip'])*advantages)
                    clipped_value=old_value+(value-old_value).clamp(-cfg['value_clip'],cfg['value_clip'])
                    value_loss=t.maximum((value-returns).square(),(clipped_value-returns).square())
                    terms.append((policy_loss+cfg['value_coefficient']*value_loss-cfg['entropy_coefficient']*dist.entropy()).sum()+aux*ce)
                    batch_kl.append(((ratio-1)-log_ratio).detach().mean())
                loss=t.stack(terms).sum()/sum(len(b) for _,b in batch)
                if not t.isfinite(loss):raise FloatingPointError('Nonfinite stage-five loss')
                self.optimizer.zero_grad(set_to_none=True);loss.backward()
                t.nn.utils.clip_grad_norm_(self.policy.parameters(),cfg['max_grad_norm'],error_if_nonfinite=True);self.optimizer.step()
                self.updates+=1;self.supervised_updates+=int(teacher_mode);losses.append(float(loss.item()))
                kl=float(t.stack(batch_kl).mean().item()) if batch_kl else 0.;kls.append(kl)
                self.duty.finish(began)
                if not teacher_mode and kl>cfg['target_kl']*1.5:break
            if not teacher_mode and kls and kls[-1]>cfg['target_kl']*1.5:break
        self.last_loss=float(np.mean(losses));self.last_update={'loss':self.last_loss,'mean_approx_kl':float(np.mean(kls)),'learning_rate':lr,'teacher_aux_weight':aux}

    def evaluate(self):
        rng_state=self.rng.getstate();cpu_rng=self.torch.get_rng_state();gpu_rng=self.torch.cuda.get_rng_state_all()
        self.rng.seed(self.config['evaluation_seed']);self.torch.manual_seed(self.config['evaluation_seed'])
        schedule=[];self.evaluation_plans=[]
        for i in range(self.config['evaluation_games']//2):
            opponent=['baseline4','tactical','type_heuristic','max_power'][i%4]
            teams=[dict(self.rng.choice(self.corpus['validation'])) for _ in range(2)]
            for team in teams:
                mons=team['packed'].split(']');self.rng.shuffle(mons);team['packed']=']'.join(mons)
            seed=[self.rng.randrange(65536) for _ in range(4)]
            schedule.extend([opponent,opponent])
            self.evaluation_plans.extend([{'teams':teams,'seed':seed,'seat':'p1'},{'teams':list(reversed(teams)),'seed':seed,'seat':'p2'}])
        rows=[]
        for start in range(0,len(schedule),len(self.workers)):rows.extend(self.rollout(schedule[start:start+len(self.workers)],self.corpus['validation'],evaluate=True))
        result={}
        for opponent in dict.fromkeys(schedule):
            games=[s for s in rows if s['opponent']==opponent];wins=sum(s['winner']==('Learner1' if s['seat']=='p1' else 'Learner2') for s in games);draws=sum(s['winner'] is None for s in games)
            result[opponent]={'games':len(games),'wins':wins,'draws':draws,'score':(wins+draws/2)/len(games),
                'move_requests':sum(s['moves'] for s in games),'hard_switch_orders':sum(s['hard_switches'] for s in games),
                'pivot_move_orders':sum(s['pivot_moves'] for s in games),'switch_opportunities':sum(s['opportunities'] for s in games),'switch_opportunities_taken':sum(s['opportunities_taken'] for s in games)}
        self.validation_games+=len(rows)
        self.evaluation_count+=1;self.last_evaluation={'training_decisions':self.decisions,'opponents':result,'pool':'development_validation_reused_not_fresh',
            'interpretation':'Paired team matchups and engine seeds, swapped seats; reused development pool, not fresh holdout. Tactical opportunities are heuristic diagnostics.',
            'paired_results':[{'opponent':s['opponent'],'teams':s['teams'],'seat':s['seat'],'winner':s['winner']} for s in rows]}
        self.metric({'type':'evaluation',**self.last_evaluation})
        atomic_json(base.RUN/'validation-latest.json',self.last_evaluation)
        self.torch.save({'encoding':ENCODING,'config':self.config,'policy':self.policy.state_dict(),'decisions':self.decisions},base.RUN/'evaluated-latest.pt')
        selection_score=sum(result[o]['score'] for o in ('baseline4','tactical','type_heuristic'))/3
        best=base.load_json(base.RUN/'best-validation.json',{'selection_score':-1})
        if selection_score>best['selection_score']:
            temporary=base.RUN/'champion.pt.tmp'
            self.torch.save({'encoding':ENCODING,'config':self.config,'policy':self.policy.state_dict(),'decisions':self.decisions,
                'validation':self.last_evaluation,'selection_score':selection_score},temporary)
            replace_with_retry(temporary,base.RUN/'champion.pt')
            atomic_json(base.RUN/'best-validation.json',{'selection_score':selection_score,'training_decisions':self.decisions,'validation':self.last_evaluation})
        self.rng.setstate(rng_state);self.torch.set_rng_state(cpu_rng);self.torch.cuda.set_rng_state_all(gpu_rng)

    def maybe_live_evaluate(self):
        return  # Stage five is local-only until separate evaluation authorization.

    def run(self,batches=0,validate=False):
        try:
            self.start_workers();self.prepare_corpus();self.checkpoint();self.status('initializing',force=True)
            while not validate and len(self.preview_data)<self.config['preview_teacher']['initial_contexts']:
                self.refresh_preview_teacher();self.train_preview_teacher();self.checkpoint()
            completed=0;consecutive=0
            while self.decisions<self.config['pilot_training_decisions'] and self.games<self.config['total_training_games']:
                self.controls();snapshots=sorted(base.RUN.glob('league-*.pt'))
                chosen_snapshot=None
                if snapshots:
                    weights=[(1-self.league_scores.get(p.name,{'rate':.5})['rate'])**2+.05 for p in snapshots]
                    chosen_snapshot=self.rng.choices(snapshots,weights=weights)[0]
                    self.frozen.load_state_dict(self.torch.load(chosen_snapshot,map_location='cuda',weights_only=True))
                warm=self.decisions<self.config['teacher_decisions'] and not validate
                mixture=self.config['training']['opponent_mixture']
                opponents=self.rng.choices(list(mixture),weights=list(mixture.values()),k=len(self.workers))
                opponents=['baseline4' if o=='historical' and not snapshots else o for o in opponents]
                if warm:opponents=['tactical']*len(self.workers)
                if validate:opponents=['tactical','baseline4','type_heuristic','self']*(len(self.workers)//4)+['self']*(len(self.workers)%4)
                batch_began=time.monotonic()
                try:states=self.rollout(opponents,self.corpus['train'],evaluate=validate,teacher_mode=warm)
                except (RuntimeError,TimeoutError,BrokenPipeError) as exc:
                    self.failures+=1;consecutive+=1;self.metric({'type':'discarded_rollout_batch','message':str(exc)})
                    if consecutive>=3:raise RuntimeError('Three consecutive simulation failures') from exc
                    self.start_workers();continue
                self.phase_timings['rollout_seconds']+=time.monotonic()-batch_began
                consecutive=0
                if validate:self.validation_games+=len(states)
                else:
                    update_began=time.monotonic();self.update_batch(states,warm);self.train_preview_teacher();self.phase_timings['update_seconds']+=time.monotonic()-update_began
                    if chosen_snapshot:
                        scores=[0.5 if s['winner'] is None else float(s['winner']==('Learner1' if s['seat']=='p1' else 'Learner2')) for s in states if s['opponent']=='historical']
                        if scores:
                            prior=self.league_scores.get(chosen_snapshot.name,{'rate':.5,'games':0})
                            self.league_scores[chosen_snapshot.name]={'rate':.9*prior['rate']+.1*float(np.mean(scores)),'games':prior['games']+len(scores)}
                    old_games=self.games;self.games+=len(states)
                    self.metric({'type':'training_batch','games':self.games,'decisions':self.decisions,'updates':self.updates,'teacher_mode':warm,
                        'loss':self.last_loss,'statistics':self.statistics,'resources':self.monitor.latest,
                        'opponents':{o:sum(s['opponent']==o for s in states) for o in set(opponents)}})
                    if old_games//self.config['training']['snapshot_every_games']<self.games//self.config['training']['snapshot_every_games']:self.snapshot()
                    if self.decisions-self.last_checkpoint_decisions>=self.config['checkpoint_every_decisions']:self.checkpoint()
                    previous=(self.last_evaluation or {}).get('training_decisions',0)
                    if self.decisions-previous>=self.config['evaluation_every_decisions']:
                        self.checkpoint();self.evaluate();self.checkpoint();self.maybe_live_evaluate()
                    if self.decisions-self.last_preview_refresh>=self.config['preview_teacher']['refresh_every_decisions']:
                        self.refresh_preview_teacher();self.checkpoint()
                    self.status('teacher_training' if warm else 'training',force=True)
                    if self.games%128<len(states):print(f'Games {self.games}; decisions {self.decisions}; updates {self.updates}; loss {self.last_loss:.4f}; switches {self.statistics["hard_switch_orders"]}',flush=True)
                completed+=1
                if not validate and time.monotonic()-self.last_resize>60 and len(self.workers)<self.config['parallel_battles']:
                    import psutil
                    if psutil.virtual_memory().available/1024**3>self.config['resources']['min_system_available_gib']+2:
                        del states
                        self.start_workers()
                if batches and completed>=batches:
                    self.checkpoint();self.status('validation_complete' if validate else 'pilot_complete','Bounded verification complete',force=True);return
            self.checkpoint();self.status('stage_complete','Decision/game safety ceiling reached',force=True)
        except (InterruptedError,WindowComplete) as exc:
            self.checkpoint();self.status('window_complete' if isinstance(exc,WindowComplete) else 'stopped',str(exc),force=True)
        except BaseException as exc:
            try:self.checkpoint()
            except Exception:traceback.print_exc()
            self.status('failed',str(exc),force=True);raise
        finally:
            for w in self.workers:w.close()
            self.monitor.close();self.lock_file.close();self.job.close()
            if hasattr(self,'power_api'):self.power_api(0x80000000)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('command',choices=['run','validate','status','pause','resume','stop']);p.add_argument('--config',default='configs/stage5-20261030.json');p.add_argument('--batches',type=int,default=0);p.add_argument('--deadline',type=float);a=p.parse_args()
    config=base.load_json(base.ROOT/a.config);base.RUN=(base.ROOT/config['run_directory']).resolve();base.RUN.relative_to(base.ROOT)
    base.CONTROL,base.STATUS,base.ENCODING=base.RUN/'control.json',base.RUN/'status.json',ENCODING
    if a.command in ('pause','resume','stop'):atomic_json(base.CONTROL,{'action':'run' if a.command=='resume' else a.command,'requested_at':time.time()});print('Control requested; check status for acknowledgement.');return
    if a.command=='status':
        s=latest_status(base.STATUS)
        if 'updated_at_unix' in s:s['heartbeat_age_seconds']=round(time.time()-s['updated_at_unix'],1)
        print(json.dumps(s,indent=2));return
    if base.read_control()=='stop':raise InterruptedError('Explicit stop is set; start through stage5.ps1 to begin a new session')
    base.STAGE5_DEADLINE=min(a.deadline or config['window_end_unix'],config['window_end_unix'],time.time()+config['maximum_session_seconds'])
    Stage5(config).run(a.batches or (10 if a.command=='validate' else 0),validate=a.command=='validate')


if __name__=='__main__':
    code=0
    try:main()
    except BaseException:traceback.print_exc();code=1
    sys.stdout.flush();sys.stderr.flush()
    if 'torch' in sys.modules:os._exit(code)
    sys.exit(code)
