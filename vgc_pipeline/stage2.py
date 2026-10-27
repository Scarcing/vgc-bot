"""Curated-team curriculum and synchronous batched recurrent self-play.

All simulators stay local. Policy weights are fixed for a complete rollout batch.
The original pilot encoder, checkpoints and live client remain compatible.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import sys
import time
import traceback

import numpy as np
from . import __main__ as base
from .bridge import Bridge
from .storage import atomic_json, latest_status, replace_with_retry

ENCODING = 'cts-hash512-structured320-joint128-structured128-gru128-v2'


def teacher_indices(message, key='heuristic'):
    if message['phase'] != 'move':
        return None  # A damage heuristic supplies no preview/switch supervision.
    scores = [x[key] for x in message['baseline']]
    best = max(scores)
    return [i for i, x in enumerate(scores) if math.isclose(x, best)]


def packed_inputs(torch, messages, device):
    """One transfer per tensor, with a separate legal-action mask."""
    n = len(messages)
    width = max(len(m['actions']) for m in messages)
    dim = len(messages[0]['actions'][0])
    actions = np.zeros((n, width, dim), dtype=np.float32)
    mask = np.zeros((n, width), dtype=np.bool_)
    for i, msg in enumerate(messages):
        actions[i, :len(msg['actions'])] = msg['actions']
        mask[i, :len(msg['actions'])] = True
    observations=np.asarray([m['observation'] for m in messages],dtype=np.float32)
    if not np.isfinite(observations).all() or not np.isfinite(actions).all():
        raise ValueError('Nonfinite player-view features; refuse policy inference')
    return (torch.as_tensor(observations, device=device),
            torch.as_tensor(actions, device=device), torch.as_tensor(mask, device=device))


class Stage2(base.Pipeline):
    def __init__(self, config):
        self.workers = []
        self.supervised_updates = 0
        super().__init__(config)
        source_files=['tools/showdown_bridge.cjs','tools/features_v2.cjs','vgc_pipeline/model.py','vgc_pipeline/stage2.py',
            'vgc_pipeline/__main__.py','vgc_pipeline/resources.py','vgc_pipeline/storage.py','vgc_pipeline/bridge.py']
        manifest={'encoding':ENCODING,'config_hash':self.config_hash,
            'simulator_commit':self.source_commit,
            'source_sha256':{name:hashlib.sha256((base.ROOT/name).read_bytes()).hexdigest() for name in source_files}}
        prior_manifest=base.load_json(base.RUN/'implementation.json')
        if prior_manifest is not None and prior_manifest!=manifest:
            raise RuntimeError('Training implementation changed; use a new run directory or explicit migration')
        atomic_json(base.RUN/'implementation.json',manifest)
        if not (base.RUN / 'latest.json').exists():
            source = base.ROOT / config['initial_checkpoint']
            if hashlib.sha256(source.read_bytes()).hexdigest() != config['initial_checkpoint_sha256']:
                raise RuntimeError('Initial pilot fingerprint changed')
            old = self.torch.load(source, map_location='cuda', weights_only=False)
            # Preserve the pilot behavior initially; new structured weights start at zero.
            state = self.policy.state_dict()
            for name, target in state.items():
                old_value = old['policy'][name]
                if target.shape == old_value.shape:
                    target.copy_(old_value)
                elif name in ('observation.0.weight', 'action.0.weight'):
                    target.zero_()
                    target[:, :old_value.shape[1]].copy_(old_value)
                else:
                    raise RuntimeError('Unsupported pilot-to-stage2 parameter conversion')
            self.policy.load_state_dict(state)
            self.frozen.load_state_dict(state)
            atomic_json(base.RUN / 'initialization.json', {'source': str(source),
                'sha256': config['initial_checkpoint_sha256'], 'new_feature_weights': 'zero',
                'optimizer': 'fresh', 'encoding': ENCODING})

    def publish_status(self, payload):
        payload.update({'parallel_battles': self.config['parallel_battles'],
            'curriculum_phase': 'type-aware baseline imitation' if self.decisions < self.config['teacher_decisions'] else 'mixed-opponent PPO self-play',
            'teacher_decision_budget': self.config['teacher_decisions'],
            'encoding': ENCODING, 'team_source': self.config['corpus_path'],
            'playing_strength': 'Stage-two experimental policy; competitive skill and explanations not yet validated',
            'decision_count_semantics': 'Aggregate requests, including fixed-opponent and teacher turns; excludes evaluation',
            'gpu_temperature_enforcement': 'Software pause at safe computation boundary; driver temperature target unsupported'})
        super().publish_status(payload)

    def start_workers(self):
        for worker in self.workers:
            worker.close()
        self.workers = []
        for i in range(self.config['parallel_battles']):
            self.workers.append(Bridge(self.config['node'], base.ROOT, base.RUN / f'simulator-{i}.log'))

    def prepare_corpus(self):
        source = base.ROOT / self.config['corpus_path']
        path = base.RUN / 'corpus.json'
        if not path.exists():
            replace_with_retry(_copy_temp(source, path), path)
        self.corpus_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        if getattr(self, 'expected_corpus_hash', None) not in (None, self.corpus_hash):
            raise RuntimeError('Curated corpus changed since checkpoint')
        self.corpus = base.load_json(path)
        if self.corpus['simulator_commit'] != self.source_commit:
            raise RuntimeError('Corpus simulator mismatch')
        for a, b in [('train', 'validation'), ('train', 'test'), ('validation', 'test')]:
            for first in self.corpus[a]:
                for second in self.corpus[b]:
                    if len(set(first['species']) & set(second['species'])) >= 5:
                        raise RuntimeError('Near-identical team family crosses splits')

    def rollout(self, opponents, pool, evaluate=False, teacher_mode=False):
        t = self.torch
        states = []
        for i, opponent in enumerate(opponents):
            seat = self.rng.choice(['p1', 'p2'])
            teams = [self.rng.choice(pool) for _ in range(2)]
            self.workers[i].send({'type': 'start', 'teams': [x['packed'] for x in teams],
                'seed': [self.rng.randrange(65536) for _ in range(4)], 'baselines': True, 'encoding': 'structured-v2'})
            states.append({'opponent': opponent, 'seat': seat, 'done': False, 'winner': None,
                'requests': 0, 'histories': {'p1': [], 'p2': []}, 'trainable': True,
                'hidden': {s: t.zeros(1, self.policy.hidden, device=self.device) for s in ('p1', 'p2')},
                'friendly': 0, 'attacks': 0, 'teams': [x['id'] for x in teams]})
        while not all(s['done'] for s in states):
            self.controls('evaluating' if evaluate else 'teacher_rollout' if teacher_mode else 'training')
            pending = []
            for i, s in enumerate(states):
                if s['done']:
                    continue
                msg = self.workers[i].receive()
                if msg['type'] == 'choice_unavailable':
                    self.unavailable_choices += 1
                    s['histories'] = {'p1': [], 'p2': []}
                    s['trainable'] = False
                    continue
                if msg['type'] == 'end':
                    s['done'], s['winner'] = True, msg['winner']
                    continue
                if msg['type'] != 'request':
                    raise RuntimeError(str(msg))
                s['requests'] += 1
                if s['requests'] > self.config['max_requests_per_game']:
                    raise RuntimeError('Game request limit; discard rollout batch')
                learner = teacher_mode or s['opponent'] == 'self' or msg['seat'] == s['seat']
                if learner or s['opponent'] == 'historical':
                    pending.append((i, msg, learner))
                else:
                    key = 'power' if s['opponent'] == 'max_power' else 'heuristic'
                    best = teacher_indices(msg, key) if s['opponent'] != 'random' else None
                    index = self.rng.choice(best) if best else self.rng.randrange(len(msg['choices']))
                    self.send_choice(i, msg, index, evaluate)
            # Historical opponents share a frozen snapshot for this entire batch.
            for learner in (True, False):
                group = [p for p in pending if p[2] == learner]
                if not group:
                    continue
                messages = [p[1] for p in group]
                obs, actions, mask = packed_inputs(t, messages, self.device)
                hidden = t.cat([states[i]['hidden'][msg['seat']] for i, msg, _ in group], dim=0)
                model = self.policy if learner else self.frozen
                started = time.monotonic()
                with t.no_grad():
                    dist, values, new_hidden = model.forward_batch(obs, actions, hidden, mask)
                    chosen = dist.sample()
                    if teacher_mode:
                        chosen = t.tensor([self.rng.choice(teacher_indices(m) or list(range(len(m['choices'])))) for m in messages], device=self.device)
                    indices, logps, old_values = chosen.cpu().tolist(), dist.log_prob(chosen).cpu().tolist(), values.cpu().tolist()
                    old_hiddens = hidden.cpu().tolist()
                self.duty.finish(started)
                for j, (i, msg, _) in enumerate(group):
                    s = states[i]
                    s['hidden'][msg['seat']] = new_hidden[j:j+1]
                    index = indices[j]
                    if learner:
                        s['friendly'] += msg['baseline'][index]['friendlyDamage']
                        s['attacks'] += msg['baseline'][index]['attacks']
                    if learner and not evaluate and s['trainable']:
                        s['histories'][msg['seat']].append({'observation': msg['observation'], 'actions': msg['actions'],
                            'index': index, 'logp': logps[j], 'value': old_values[j], 'hidden': old_hiddens[j],
                            'teacher': teacher_indices(msg)})
                    self.send_choice(i, msg, index, evaluate)
        return states

    def send_choice(self, i, msg, index, evaluate):
        if not evaluate:
            self.decisions += 1
        self.last_choice = {'worker': i, 'seat': msg['seat'], 'phase': msg['phase'], 'turn': msg['turn'],
            'order': msg['choices'][index], 'candidate_orders': len(msg['choices'])}
        self.workers[i].send({'type': 'choose', 'seat': msg['seat'], 'id': msg['id'], 'index': index})

    def update_batch(self, states, teacher_mode=False):
        t, cfg = self.torch, self.config['training']
        segments = []
        for s in states:
            for seat, trajectory in s['histories'].items():
                reward = 0 if s['winner'] is None else 1 if s['winner'] == ('Learner1' if seat == 'p1' else 'Learner2') else -1
                for j, step in enumerate(trajectory):
                    step['return'] = reward * cfg['discount'] ** (len(trajectory) - j - 1)
                for start in range(0, len(trajectory), cfg['sequence_length']):
                    segments.append(trajectory[start:start+cfg['sequence_length']])
        losses=[]
        aux = cfg['teacher_aux_coefficient'] * max(0, 1-self.decisions/cfg['teacher_aux_decay_decisions'])
        for _ in range(cfg['ppo_epochs']):
            self.rng.shuffle(segments)
            for start in range(0, len(segments), cfg['minibatch_sequences']):
                self.controls('teacher_updating' if teacher_mode else 'updating')
                batch = segments[start:start+cfg['minibatch_sequences']]
                hidden = t.tensor([s[0]['hidden'] for s in batch], device=self.device)
                terms = []
                started = time.monotonic()
                for step_index in range(max(map(len, batch))):
                    present = [i for i,s in enumerate(batch) if step_index < len(s)]
                    steps = [batch[i][step_index] for i in present]
                    obs, actions, mask = packed_inputs(t, steps, self.device)
                    idx = t.tensor(present, device=self.device)
                    dist, value, next_hidden = self.policy.forward_batch(obs, actions, hidden.index_select(0,idx), mask)
                    # index_copy preserves recurrence and gradients for every active sequence.
                    hidden = hidden.index_copy(0, idx, next_hidden)
                    returns = t.tensor([s['return'] for s in steps], device=self.device)
                    value_loss = (value-returns).square()
                    teaching = []
                    for row, step in enumerate(steps):
                        if step['teacher'] is not None:
                            # Uniform over tied best actions; no arbitrary tie preference.
                            teaching.append(-dist.logits[row,step['teacher']].mean())
                    ce = t.stack(teaching).sum() if teaching else value.sum()*0
                    if teacher_mode:
                        terms.append(ce + 0.1*value_loss.sum())
                    else:
                        chosen = t.tensor([s['index'] for s in steps], device=self.device)
                        old_logp = t.tensor([s['logp'] for s in steps], device=self.device)
                        advantage = returns-t.tensor([s['value'] for s in steps], device=self.device)
                        ratio = (dist.log_prob(chosen)-old_logp).exp()
                        policy_loss = -t.minimum(ratio*advantage,ratio.clamp(1-cfg['ppo_clip'],1+cfg['ppo_clip'])*advantage)
                        terms.append((policy_loss + cfg['value_coefficient']*value_loss - cfg['entropy_coefficient']*dist.entropy()).sum() + aux*ce)
                loss=t.stack(terms).sum()/sum(map(len,batch))
                if not t.isfinite(loss):
                    raise FloatingPointError('Nonfinite batched loss')
                self.optimizer.zero_grad(set_to_none=True)
                loss.backward()
                t.nn.utils.clip_grad_norm_(self.policy.parameters(),cfg['max_grad_norm'],error_if_nonfinite=True)
                self.optimizer.step()
                self.updates+=1
                self.supervised_updates+=int(teacher_mode)
                losses.append(float(loss.item()))
                self.duty.finish(started)
        self.last_loss=sum(losses)/max(len(losses),1)

    def snapshot(self):
        path=base.RUN/f'league-{self.games:08d}.pt'
        self.torch.save(self.policy.state_dict(),path)
        paths=sorted(base.RUN.glob('league-*.pt'))
        while len(paths)>self.config['resources']['league_keep']:
            # Retain both the oldest anchor and newest snapshot; thin dense intervals.
            numbers=[int(p.stem.split('-')[1]) for p in paths]
            drop=min(range(1,len(paths)-1),key=lambda i:numbers[i+1]-numbers[i-1])
            paths.pop(drop).unlink()

    def evaluate(self):
        n=self.config['evaluation_games']
        opponents=['random','max_power','type_heuristic']
        schedule=[opponents[i%3] for i in range(n)]
        results=[]
        for start in range(0,n,len(self.workers)):
            results.extend(self.rollout(schedule[start:start+len(self.workers)],self.corpus['validation'],evaluate=True))
        report={}
        for opp in opponents:
            rows=[s for s in results if s['opponent']==opp]
            wins=sum(s['winner']==('Learner1' if s['seat']=='p1' else 'Learner2') for s in rows)
            draws=sum(s['winner'] is None for s in rows)
            report[opp]={'games':len(rows),'wins':wins,'draws':draws,'score':(wins+draws/2)/len(rows),
                'direct_friendly_target_attacks':sum(s['friendly'] for s in rows),'damaging_actions':sum(s['attacks'] for s in rows)}
        self.evaluation_count+=1
        self.last_evaluation={'opponents':report,'pool':'curated_validation','training_decisions':self.decisions,
            'interpretation':'Small monitoring sample; fixed seat-paired frozen evaluation still required; no ladder rating claim'}
        self.metric({'type':'evaluation',**self.last_evaluation})

    def run(self, batches=0, validate=False):
        try:
            self.start_workers()
            self.prepare_corpus()
            self.checkpoint()
            self.status('initializing',force=True)
            completed_batches=0
            consecutive_failures=0
            while self.games<self.config['total_training_games'] and self.decisions<self.config['pilot_training_decisions']:
                self.controls()
                teacher_mode=self.decisions<self.config['teacher_decisions'] and not validate
                snapshots=sorted(base.RUN.glob('league-*.pt'))
                if snapshots:
                    self.frozen.load_state_dict(self.torch.load(self.rng.choice(snapshots),map_location='cuda',weights_only=True))
                mixture=self.config['training']['opponent_mixture']
                opponents=self.rng.choices(list(mixture),weights=list(mixture.values()),k=len(self.workers))
                opponents=['self' if o=='historical' and not snapshots else o for o in opponents]
                if teacher_mode:
                    opponents=['type_heuristic']*len(self.workers)
                if validate:
                    opponents=['random','max_power','type_heuristic','self']*(len(self.workers)//4)+['self']*(len(self.workers)%4)
                try:
                    states=self.rollout(opponents,self.corpus['train'],evaluate=validate,teacher_mode=teacher_mode)
                except (RuntimeError,TimeoutError,BrokenPipeError) as exc:
                    self.failures+=1
                    consecutive_failures+=1
                    self.metric({'type':'discarded_rollout_batch','message':str(exc)})
                    if consecutive_failures>=3:
                        raise RuntimeError('Three consecutive rollout failures; inspect before restarting') from exc
                    self.start_workers()
                    continue
                consecutive_failures=0
                if not validate:
                    self.update_batch(states,teacher_mode)
                    previous_games=self.games
                    self.games+=len(states)
                    for s in states:
                        self.metric({'type':'training_game','batch_completed_games':self.games,'decisions':self.decisions,
                            'opponent':s['opponent'],'teacher_mode':teacher_mode,'winner':s['winner'],'learner_seat':s['seat'],
                            'team_ids':s['teams'],'loss':self.last_loss,'direct_friendly_target_attacks':s['friendly'],'damaging_actions':s['attacks']})
                    if previous_games//self.config['training']['snapshot_every_games']<self.games//self.config['training']['snapshot_every_games']:
                        self.snapshot()
                    self.checkpoint()
                    last_eval_decisions=(self.last_evaluation or {}).get('training_decisions',0)
                    if self.decisions-last_eval_decisions>=self.config['evaluation_every_decisions']:
                        self.evaluate()
                        self.checkpoint()
                    self.status('teacher_training' if teacher_mode else 'training',force=True)
                    print(f'Games {self.games}; decisions {self.decisions}; updates {self.updates}; loss {self.last_loss:.4f}; teacher {teacher_mode}',flush=True)
                else:
                    self.validation_games+=len(states)
                    self.status('validating',force=True)
                completed_batches+=1
                if batches and completed_batches>=batches:
                    self.status('validation_complete' if validate else 'pilot_complete','Bounded verification run complete',force=True)
                    return
            self.checkpoint()
            self.status('stage_complete','Stage-two decision budget reached; frozen evaluation required',force=True)
        except InterruptedError as exc:
            self.checkpoint()
            self.status('stopped',str(exc),force=True)
        except BaseException as exc:
            try:
                self.checkpoint()
            except Exception:
                traceback.print_exc()
            self.status('failed',str(exc),force=True)
            raise
        finally:
            for worker in self.workers:
                worker.close()
            self.monitor.close()
            self.lock_file.close()
            self.job.close()


def _copy_temp(source, target):
    temporary=target.with_suffix('.json.tmp')
    temporary.write_bytes(source.read_bytes())
    return temporary


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['run','validate','status','pause','resume','stop'])
    parser.add_argument('--config',default='configs/stage2.json')
    parser.add_argument('--batches',type=int,default=0)
    args=parser.parse_args()
    config=base.load_json(base.ROOT/args.config)
    base.RUN=(base.ROOT/config['run_directory']).resolve()
    base.RUN.relative_to(base.ROOT)  # Refuse paths outside this workspace.
    base.CONTROL,base.STATUS=base.RUN/'control.json',base.RUN/'status.json'
    base.ENCODING=ENCODING
    if args.command in ('pause','resume','stop'):
        atomic_json(base.CONTROL,{'action':{'pause':'pause','resume':'run','stop':'stop'}[args.command],'requested_at':time.time()})
        print('Control requested; check status for acknowledgement.')
    elif args.command=='status':
        status=latest_status(base.STATUS)
        if 'updated_at_unix' in status:
            status['heartbeat_age_seconds']=round(time.time()-status['updated_at_unix'],1)
        print(json.dumps(status,indent=2))
    else:
        if args.command=='validate' and args.batches<=0:
            args.batches=10
        if base.read_control()=='stop':
            atomic_json(base.CONTROL,{'action':'run'})
        Stage2(config).run(args.batches,validate=args.command=='validate')


if __name__=='__main__':
    exit_code=0
    try:
        main()
    except BaseException:
        traceback.print_exc()
        exit_code=1
    # This installed Python 3.15 / torch 2.14.1 CUDA runtime reproducibly faults
    # in interpreter finalization, even in a standalone CUDA smoke test. All
    # checkpoints, logs, children, monitor and job cleanup finish before here.
    # Preserve failures and let Windows release CUDA resources on process exit.
    sys.stdout.flush()
    sys.stderr.flush()
    if 'torch' in sys.modules and sys.modules['torch'].cuda.is_initialized():
        os._exit(exit_code)
    sys.exit(exit_code)
