"""Train-split tactical sampling and outcome-based bring-four supervision.

The teacher is the immutable stage-four policy. Labels are noisy paired rollouts,
not expert ground truth. Opponent sets never enter the learner's observation.
"""
from collections import defaultdict
import itertools
import json
import time

import numpy as np

from . import __main__ as base
from .stage4 import packed3
from .storage import atomic_json, replace_with_retry


def candidate_indices(message, baseline_probabilities):
    """Cover all 15 subsets and two distinct unordered lead pairs per subset."""
    groups = defaultdict(list)
    for i, choice in enumerate(message['choices']):
        groups[''.join(sorted(choice[5:]))].append(i)
    selected = []
    for indices in groups.values():
        first = max(indices, key=lambda i: baseline_probabilities[i])
        alternatives = [i for i in indices if set(message['choices'][i][5:7]) != set(message['choices'][first][5:7])]
        second = max(alternatives, key=lambda i: message['teacher_v5'][i]['score'])
        selected.extend([first, second])
    return selected


def conditional_preview_loss(torch, logits, indices, scores, games, temperature=.25):
    """Conditional distribution: untested candidates are never labeled as losses."""
    index = torch.as_tensor(indices, device=logits.device)
    rates = torch.as_tensor([(s + 4) / (n + 8) for s, n in zip(scores, games)], device=logits.device)
    targets = torch.softmax((rates - rates.mean()) / temperature, 0)
    return -(targets * torch.log_softmax(logits.index_select(0, index), 0)).sum()


class Curriculum5:
    def plan_training_game(self, pool, evaluate):
        if evaluate and getattr(self,'evaluation_plans',None):
            plan=self.evaluation_plans.pop(0);self.next_evaluation_seed=plan['seed']
            return [dict(x) for x in plan['teams']],plan['seat'],'natural',{},None
        teams = [dict(self.rng.choice(pool)) for _ in range(2)]
        seat = self.rng.choice(['p1', 'p2'])
        theme = 'natural'; forced = {}; scenario = None
        if not evaluate and self.rng.random() < self.config['curriculum']['fraction']:
            theme = self.rng.choice(['conversion', 'anti_steel', 'switch_pressure', 'varied_hp'])
            required = {
                'conversion': (['Sylveon'], ['Annihilape']),
                'anti_steel': (['Gholdengo'], ['Archaludon']),
                'switch_pressure': (['Rillaboom'], ['Archaludon']),
                'varied_hp': ([], []),
            }[theme]
            own_index = 0 if seat == 'p1' else 1
            for side, names in zip([own_index, 1-own_index], required):
                eligible = [x for x in pool if set(names).issubset(x['species'])]
                if theme=='switch_pressure' and side==own_index:
                    answers=[x for x in eligible if {'Garchomp','Gholdengo','Annihilape'} & set(x['species'])]
                    if answers:eligible=answers
                if not eligible: raise RuntimeError(f'Curriculum has no train team for {names}')
                teams[side] = dict(self.rng.choice(eligible))
            scenario = {'theme':theme, 'seat':seat, 'own_hp':self.rng.uniform(.3,.85), 'foe_hp':self.rng.uniform(.5,1.)}
        for i, team in enumerate(teams):
            mons = team['packed'].split(']'); self.rng.shuffle(mons); team['packed'] = ']'.join(mons)
            if theme != 'natural':
                desired = required[0 if ('p1' if i==0 else 'p2')==seat else 1]
                species = [m.split('|')[1] or m.split('|')[0] for m in mons]
                normalize = lambda s: ''.join(c for c in s.lower() if c.isalnum())
                leading = [j+1 for j, s in enumerate(species) if normalize(s) in {normalize(x) for x in desired}]
                remainder = [j+1 for j in range(6) if j+1 not in leading]; self.rng.shuffle(remainder)
                order = (leading + remainder)[:4]; order[2:] = sorted(order[2:])
                forced['p1' if i==0 else 'p2'] = 'team ' + ''.join(map(str,order))
        if not evaluate: self.curriculum_counts[theme] = self.curriculum_counts.get(theme,0)+1
        return teams, seat, theme, forced, scenario

    def prepare_preview_data(self):
        path = base.RUN/'preview-teacher.pt'
        self.preview_data = self.torch.load(path, map_location='cpu', weights_only=False) if path.exists() else []
        self.preview_data = self.preview_data[-self.config['preview_teacher']['contexts_keep']:]
        if self.preview_data:
            self.preview_generation=max(self.preview_generation,max(r['generation'] for r in self.preview_data)+1)
            self.preview_teacher_games=max(self.preview_teacher_games,sum(sum(r['games']) for r in self.preview_data))

    def refresh_preview_teacher(self):
        t = self.torch; cfg = self.config['preview_teacher']
        # Save random streams so monitoring/teacher work does not perturb PPO sampling.
        random_state = self.rng.getstate(); cpu = t.get_rng_state(); gpu = t.cuda.get_rng_state_all()
        try:
            self.controls('preview_teacher')
            own, foe = [dict(self.rng.choice(self.corpus['train'])) for _ in range(2)]
            # Randomize team order: teacher contexts must cover index permutations too.
            for team in (own,foe):
                mons=team['packed'].split(']');self.rng.shuffle(mons);team['packed']=']'.join(mons)
            probe = self.workers[0]
            probe.send({'type':'start','teams':[own['packed'],foe['packed']],'seed':[5,10,30,1]})
            a,b=probe.receive(),probe.receive()
            message=a if a['seat']=='p1' else b
            assert a['phase']==b['phase']=='preview'
            with t.no_grad():
                obs,actions,mask,classes=packed3(t,[message['baseline4']],self.device)
                distribution,_,_=self.mentor.forward_batch(obs,actions,t.zeros(1,self.mentor.hidden,device=self.device),mask,classes)
            selected=candidate_indices(message,distribution.probs[0].cpu().tolist())
            generation=self.preview_generation
            jobs=[(i,seed) for i in selected for seed in range(cfg['seeds'])]
            rows=[]
            for offset in range(0,len(jobs),len(self.workers)):
                states=[]
                for worker,(index,seed) in zip(self.workers,jobs[offset:offset+len(self.workers)]):
                    seat='p1' if seed%2==0 else 'p2'
                    teams=[own['packed'],foe['packed']] if seat=='p1' else [foe['packed'],own['packed']]
                    worker.send({'type':'start','teams':teams,'seed':[2026,1030,generation+1,seed+1]})
                    states.append({'seat':seat,'index':index,'seed':seed,'done':False,'requests':0,
                        'hidden':{s:t.zeros(1,self.mentor.hidden,device=self.device) for s in ('p1','p2')}})
                while not all(s['done'] for s in states):
                    self.controls('preview_teacher');batch=[]
                    for i,state in enumerate(states):
                        if state['done']:continue
                        msg=self.workers[i].receive()
                        if msg['type']=='end':
                            state['done']=True
                            state['result']=.5 if msg['winner'] is None else float(msg['winner']==('Learner1' if state['seat']=='p1' else 'Learner2'))
                            continue
                        if msg['type']!='request':raise RuntimeError(f'Preview teacher aborted: {msg}')
                        state['requests']+=1
                        if state['requests']>self.config['max_requests_per_game']:raise RuntimeError('Preview teacher request ceiling')
                        batch.append((i,msg))
                    if batch:
                        began=time.monotonic()
                        with t.no_grad():
                            obs,actions,mask,classes=packed3(t,[m['baseline4'] for _,m in batch],self.device)
                            hidden=t.cat([states[i]['hidden'][m['seat']] for i,m in batch])
                            dist,_,h=self.mentor.forward_batch(obs,actions,hidden,mask,classes)
                            for j,(i,msg) in enumerate(batch):
                                state=states[i];state['hidden'][msg['seat']]=h[j:j+1]
                                generator=t.Generator(device=self.device).manual_seed(10302026+generation*10000+state['seed']*1000+state['requests'])
                                index=int(t.multinomial(dist.probs[j],1,generator=generator))
                                if msg['phase']=='preview' and msg['seat']==state['seat']:
                                    index=msg['choices'].index(message['choices'][state['index']])
                                self.workers[i].send({'type':'choose','seat':msg['seat'],'id':msg['id'],'index':index})
                        self.duty.finish(began)
                rows.extend({k:s[k] for k in ('seat','index','seed','result','requests')} for s in states)
                self.preview_teacher_games+=len(states)
                self.status('preview_teacher',force=True)
            scores=[sum(r['result'] for r in rows if r['index']==i) for i in selected]
            games=[sum(r['index']==i for r in rows) for i in selected]
            record={'observation':np.asarray(message['observation'],dtype=np.float32),
                'actions':np.asarray(message['actions'],dtype=np.float32),'action_classes':message['action_classes'],
                'indices':selected,'scores':scores,'games':games,'teams':[own['id'],foe['id']],
                'generation':generation,'source_split':'train','rows':rows}
            self.preview_data.append(record);self.preview_data=self.preview_data[-cfg['contexts_keep']:]
            tmp=base.RUN/'preview-teacher.pt.tmp';t.save(self.preview_data,tmp);replace_with_retry(tmp,base.RUN/'preview-teacher.pt')
            self.preview_generation+=1;self.last_preview_refresh=self.decisions
            atomic_json(base.RUN/'preview-teacher-summary.json',{'contexts':len(self.preview_data),
                'completed_teacher_games':self.preview_teacher_games,'generation':self.preview_generation,
                'last_teams':record['teams'],'last_scores':scores,'games_per_candidate':cfg['seeds'],
                'subsets':15,'distinct_lead_pairs_per_subset':2,'tested_candidates':len(selected),
                'source':'Train split only; paired full-battle frozen-baseline rollouts; smoothed noisy targets, not expert labels'})
            self.metric({'type':'preview_teacher_refresh','generation':generation,'games':len(rows),'teams':record['teams']})
        finally:
            self.rng.setstate(random_state)
            # Advance dedicated teacher selection on the next call despite restoring PPO RNG.
            self.rng.random()
            t.set_rng_state(cpu);t.cuda.set_rng_state_all(gpu)

    def train_preview_teacher(self):
        if not self.preview_data:return
        t=self.torch;cfg=self.config['preview_teacher'];losses=[]
        for _ in range(cfg['updates_per_batch']):
            self.controls('preview_updating');began=time.monotonic()
            records=self.rng.sample(self.preview_data,min(cfg['batch_contexts'],len(self.preview_data)))
            obs,actions,mask,classes=packed3(t,records,self.device)
            distribution,_,_=self.policy.forward_batch(obs,actions,t.zeros(len(records),self.policy.hidden,device=self.device),mask,classes)
            loss=t.stack([conditional_preview_loss(t,distribution.logits[j],r['indices'],r['scores'],r['games'],cfg['temperature']) for j,r in enumerate(records)]).mean()*cfg['coefficient']
            if not t.isfinite(loss):raise FloatingPointError('Nonfinite preview loss')
            self.optimizer.zero_grad(set_to_none=True);loss.backward()
            t.nn.utils.clip_grad_norm_(self.policy.parameters(),.5,error_if_nonfinite=True);self.optimizer.step()
            self.preview_updates+=1;self.updates+=1;losses.append(float(loss.detach()))
            self.duty.finish(began)
        self.last_preview_loss=float(np.mean(losses))
