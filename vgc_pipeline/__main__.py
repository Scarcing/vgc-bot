from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
from pathlib import Path
import queue
import random
import signal
import sys
import time
import traceback
from .storage import atomic_json, replace_with_retry, latest_status

ROOT = Path(__file__).resolve().parents[1]
RUN = ROOT / 'artifacts' / 'pipeline'
CONTROL = RUN / 'control.json'
STATUS = RUN / 'status.json'
CONFIG = ROOT / 'configs' / 'pipeline.json'
ENCODING = 'hashed-cts-request512-joint128-gru128-v1'


def load_json(path, default=None):
    try: return json.loads(path.read_text(encoding='utf-8'))
    except FileNotFoundError: return default


def read_control():
    try: return load_json(CONTROL, {'action': 'run'})['action']
    except (OSError, ValueError, KeyError): return 'pause'


class Pipeline:
    def __init__(self, config, validation_only=False):
        import torch
        import psutil
        from .resources import apply_limits, ResourceMonitor, DutyCycle
        from .model import Policy
        self.config, self.validation_only = config, validation_only
        self.torch = torch
        RUN.mkdir(parents=True, exist_ok=True)
        self.lock_file = (RUN / 'run.lock').open('a+b')
        import msvcrt
        self.lock_file.seek(0)
        try: msvcrt.locking(self.lock_file.fileno(), msvcrt.LK_NBLCK, 1)
        except OSError: raise RuntimeError('A pipeline process already holds the run lock')
        self.job = apply_limits(config['resources'])
        torch.set_num_threads(config['resources']['torch_threads'])
        torch.set_num_interop_threads(1)
        if not torch.cuda.is_available(): raise RuntimeError('CUDA required for this profile')
        fraction = config['resources']['torch_vram_gib'] * 1024 ** 3 / torch.cuda.get_device_properties(0).total_memory
        if not 0 < fraction < 1: raise ValueError('Invalid VRAM budget')
        torch.cuda.set_per_process_memory_fraction(fraction, 0)
        self.device = 'cuda'
        torch.manual_seed(config['seed'])
        random.seed(config['seed'])
        self.rng = random.Random(config['seed'])
        self.policy = Policy(config['model']).to(self.device)
        self.optimizer = torch.optim.Adam(self.policy.parameters(), lr=config['training']['learning_rate'])
        self.frozen = Policy(config['model']).to(self.device).eval()
        self.monitor = ResourceMonitor(config['resources'], ROOT)
        self.monitor.start()
        self.duty = DutyCycle(config['resources']['gpu_work_duty_fraction'])
        self.bridge = None
        self.games, self.decisions, self.updates = 0, 0, 0
        self.evaluation_count, self.failures, self.validation_games = 0, 0, 0
        self.last_loss, self.last_evaluation, self.last_choice = None, None, None
        self.last_checkpoint = None
        self.unavailable_choices = 0
        self.started = time.monotonic()
        self.last_status = 0
        self.telemetry_write_errors = 0
        self.last_telemetry_warning = -float('inf')
        self.last_checkpoint_decisions = 0
        self.config_hash = hashlib.sha256(json.dumps(config, sort_keys=True).encode()).hexdigest()
        self.source_commit = __import__('subprocess').check_output(
            ['git', '-C', str(ROOT / 'vendor/pokemon-showdown'), 'rev-parse', 'HEAD'], text=True).strip()
        self.restore()
        self.frozen.load_state_dict(self.policy.state_dict())
        self.session_start_decisions = self.decisions
        signal.signal(signal.SIGINT, lambda *_: atomic_json(CONTROL, {'action': 'stop'}))
        signal.signal(signal.SIGTERM, lambda *_: atomic_json(CONTROL, {'action': 'stop'}))

    def status(self, state, reason=None, force=False):
        if not force and time.monotonic() - self.last_status < 2: return
        self.last_status = time.monotonic()
        elapsed = time.monotonic() - self.started
        rate = (self.decisions - self.session_start_decisions) / max(elapsed, 1)
        self.publish_status({
            'pid': os.getpid(), 'state': state, 'reason': reason,
            'stage': self.config['stage'], 'updated_at_unix': time.time(),
            'training_games_completed': self.games, 'training_decisions': self.decisions,
            'target_training_decisions': self.config.get('pilot_training_decisions', 100000),
            'optimizer_updates': self.updates, 'simulator_failures': self.failures,
            'unavailable_choices': self.unavailable_choices,
            'validation_games_completed': self.validation_games, 'evaluations': self.evaluation_count,
            'last_loss': self.last_loss, 'last_evaluation': self.last_evaluation,
            'last_choice': self.last_choice, 'last_checkpoint': self.last_checkpoint,
            'session_seconds': round(elapsed, 1), 'session_decisions_per_second': round(rate, 2),
            'resources': self.monitor.latest,
            'guardrails': self.config['resources'],
            'effective_windows_limits': self.job.verified,
            'gpu_torch_allocated_gib': round(self.torch.cuda.memory_allocated() / 1024 ** 3, 3),
            'gpu_torch_reserved_gib': round(self.torch.cuda.memory_reserved() / 1024 ** 3, 3),
            'checkpoint_semantics': 'Completed optimizer updates; interrupted battles discarded on restart',
            'playing_strength': 'unvalidated bootstrap; no public ladder play',
            'telemetry_write_errors': self.telemetry_write_errors,
        })

    def publish_status(self, payload):
        try:
            atomic_json(STATUS, payload, timeout=0.5)
            return
        except OSError as exc:
            self.telemetry_write_errors += 1
            payload = {**payload, 'telemetry_write_errors': self.telemetry_write_errors,
                       'status_write_warning': str(exc)}
        # A progress viewer holding a file open must never kill training. Keep a
        # second atomic status copy, and let readers choose the newest heartbeat.
        try:
            atomic_json(STATUS.with_name('status-fallback.json'), payload, timeout=0.5)
        except OSError:
            pass
        if time.monotonic() - self.last_telemetry_warning >= 30:
            print('Progress-file publication blocked; training continues and will retry.', flush=True)
            self.last_telemetry_warning = time.monotonic()

    def checkpoint(self):
        t = self.torch
        path = RUN / f'checkpoint-{self.games:08d}-{self.updates:08d}.pt'
        temporary = path.with_suffix('.pt.tmp')
        t.save({'encoding': ENCODING, 'config': self.config, 'config_hash': self.config_hash,
                'simulator_commit': self.source_commit, 'policy': self.policy.state_dict(),
                'optimizer': self.optimizer.state_dict(), 'games': self.games,
                'decisions': self.decisions, 'updates': self.updates,
                'failures': self.failures, 'evaluation_count': self.evaluation_count,
                'unavailable_choices': self.unavailable_choices,
                'last_evaluation': self.last_evaluation,
                'random': self.rng.getstate(), 'torch_rng': t.get_rng_state(),
                'cuda_rng': t.cuda.get_rng_state_all(),
                'corpus_sha256': getattr(self, 'corpus_hash', None)}, temporary)
        replace_with_retry(temporary, path)
        self.last_checkpoint = str(path)
        atomic_json(RUN / 'latest.json', {'path': path.name})
        self.last_checkpoint_decisions = self.decisions
        saved = sorted(RUN.glob('checkpoint-*.pt'), key=lambda p: p.stat().st_mtime, reverse=True)
        for old in saved[self.config['resources']['checkpoint_keep']:]:
            try: old.unlink()
            except PermissionError: pass  # Retry retention next checkpoint if a viewer has it open.

    def restore(self):
        latest = load_json(RUN / 'latest.json')
        if not latest: return
        path = RUN / latest['path']
        saved = self.torch.load(path, map_location='cuda', weights_only=False)
        if saved['encoding'] != ENCODING or saved['config_hash'] != self.config_hash or saved['simulator_commit'] != self.source_commit:
            raise RuntimeError('Checkpoint/config/encoding/simulator mismatch; use a separate run directory')
        self.policy.load_state_dict(saved['policy'])
        self.optimizer.load_state_dict(saved['optimizer'])
        for key in ('games', 'decisions', 'updates', 'failures', 'evaluation_count'):
            setattr(self, key, saved[key])
        self.last_evaluation = saved['last_evaluation']
        self.unavailable_choices = saved.get('unavailable_choices', 0)
        self.rng.setstate(saved['random'])
        self.torch.set_rng_state(saved['torch_rng'].cpu())
        self.torch.cuda.set_rng_state_all([r.cpu() for r in saved['cuda_rng']])
        self.last_checkpoint = str(path)
        self.expected_corpus_hash = saved.get('corpus_sha256')

    def controls(self, phase='training'):
        action = read_control()
        if action == 'stop': raise InterruptedError('Stop requested')
        reason = self.monitor.reason
        if action == 'pause' or reason:
            self.checkpoint()
            self.torch.cuda.empty_cache()
            while True:
                action = read_control()
                if action == 'stop': raise InterruptedError('Stop requested while paused')
                reason = self.monitor.reason
                if action == 'run' and not reason: break
                self.status('paused_resource' if reason else 'paused', reason or 'User pause', force=True)
                time.sleep(1)
        self.status(phase)

    def start_bridge(self):
        from .bridge import Bridge
        if self.bridge: self.bridge.close()
        self.bridge = Bridge(self.config['node'], ROOT, RUN / 'simulator.log')

    def prepare_corpus(self):
        path = RUN / 'corpus.json'
        corpus = load_json(path)
        if not corpus:
            self.bridge.send({'type': 'corpus', 'count': sum(self.config[k] for k in ('pool_train', 'pool_validation', 'pool_test')), 'seed': self.config['seed']})
            message = self.bridge.receive()
            if message['type'] != 'corpus': raise RuntimeError(str(message))
            teams = message['teams']
            n, v = self.config['pool_train'], self.config['pool_validation']
            corpus = {'provenance': 'Showdown Champions random doubles generator; level50; duplicate items repaired; M-C validator passed',
                      'simulator_commit': self.source_commit, 'seed': self.config['seed'],
                      'train': teams[:n], 'validation': teams[n:n+v], 'test': teams[n+v:]}
            atomic_json(path, corpus)
        if corpus['simulator_commit'] != self.source_commit: raise RuntimeError('Corpus simulator mismatch')
        families = [t['family'] for split in ('train', 'validation', 'test') for t in corpus[split]]
        if len(families) != len(set(families)): raise RuntimeError('Duplicate species families cross corpus splits')
        self.corpus_hash = hashlib.sha256(path.read_bytes()).hexdigest()
        if getattr(self, 'expected_corpus_hash', None) not in (None, self.corpus_hash):
            raise RuntimeError('Corpus changed since checkpoint')
        self.corpus = corpus

    def play(self, pool, opponent='self', evaluate=False, random_both=False):
        t = self.torch
        self.controls('evaluating' if evaluate else 'training')
        teams = [self.rng.choice(pool)['packed'], self.rng.choice(pool)['packed']]
        self.bridge.send({'type': 'start', 'teams': teams, 'seed': [self.rng.randrange(65536) for _ in range(4)]})
        histories = {'p1': [], 'p2': []}
        hidden = {s: t.zeros(1, self.policy.hidden, device=self.device) for s in histories}
        learner_seat = 'p1' if self.rng.randrange(2) == 0 else 'p2'
        requests = 0
        trainable = True
        while True:
            self.controls('evaluating' if evaluate else 'training')
            msg = self.bridge.receive()
            if msg['type'] == 'choice_unavailable':
                # Hidden trapping can invalidate a request-permitted switch. The server
                # sends an updated request; finish the game but exclude its policy data.
                self.unavailable_choices += 1
                histories = {'p1': [], 'p2': []}
                trainable = False
                continue
            if msg['type'] == 'end': return histories, msg['winner'], learner_seat
            if msg['type'] != 'request': raise RuntimeError(str(msg))
            requests += 1
            if requests > self.config['max_requests_per_game']: raise RuntimeError('Game request limit exceeded; discard trajectory')
            seat = msg['seat']
            is_learner = opponent == 'self' or seat == learner_seat
            use_random = random_both or (opponent == 'random' and not is_learner)
            if use_random:
                index = self.rng.randrange(len(msg['choices']))
            else:
                obs = t.tensor(msg['observation'], dtype=t.float32, device=self.device).unsqueeze(0)
                actions = t.tensor(msg['actions'], dtype=t.float32, device=self.device)
                model = self.policy if is_learner else self.frozen
                started = time.monotonic()
                with t.no_grad():
                    dist, value, new_hidden = model(obs, actions, hidden[seat])
                    chosen = dist.sample()
                    index = int(chosen.item())
                    logp = float(dist.log_prob(chosen).item())
                    old_hidden = hidden[seat].cpu().squeeze(0).tolist()
                    hidden[seat] = new_hidden
                self.duty.finish(started)
                if is_learner and not evaluate and trainable:
                    histories[seat].append({'observation': msg['observation'], 'actions': msg['actions'],
                                            'index': index, 'logp': logp, 'value': float(value.item()),
                                            'hidden': old_hidden})
            if not evaluate and not random_both: self.decisions += 1
            self.last_choice = {'seat': seat, 'phase': msg['phase'], 'turn': msg['turn'],
                                'order': msg['choices'][index], 'candidate_orders': len(msg['choices'])}
            self.bridge.send({'type': 'choose', 'seat': seat, 'id': msg['id'], 'index': index})

    def update(self, histories, winner):
        t = self.torch
        cfg = self.config['training']
        losses = []
        for seat, trajectory in histories.items():
            if not trajectory: continue
            reward = 0 if winner is None else 1 if winner == ('Learner1' if seat == 'p1' else 'Learner2') else -1
            returns = [reward * cfg['discount'] ** (len(trajectory) - i - 1) for i in range(len(trajectory))]
            advantages = t.tensor([r - step['value'] for r, step in zip(returns, trajectory)], device=self.device)
            # Keep advantage magnitude: normalizing a terminal-reward trajectory can erase its sign.
            for _ in range(cfg['ppo_epochs']):
                for start in range(0, len(trajectory), 32):
                    self.controls('updating')
                    started = time.monotonic()
                    block = trajectory[start:start+32]
                    hidden = t.tensor(block[0]['hidden'], device=self.device).unsqueeze(0)
                    terms = []
                    for offset, step in enumerate(block):
                        obs = t.tensor(step['observation'], device=self.device).unsqueeze(0)
                        actions = t.tensor(step['actions'], device=self.device)
                        dist, value, hidden = self.policy(obs, actions, hidden)
                        logp = dist.log_prob(t.tensor(step['index'], device=self.device))
                        ratio = (logp - step['logp']).exp()
                        adv = advantages[start + offset]
                        policy_loss = -t.minimum(ratio * adv, ratio.clamp(1-cfg['ppo_clip'], 1+cfg['ppo_clip']) * adv)
                        value_loss = (value - returns[start + offset]).square()
                        terms.append(policy_loss + cfg['value_coefficient'] * value_loss - cfg['entropy_coefficient'] * dist.entropy())
                    loss = t.stack(terms).mean()
                    if not t.isfinite(loss): raise FloatingPointError('Nonfinite training loss')
                    self.optimizer.zero_grad(set_to_none=True)
                    loss.backward()
                    t.nn.utils.clip_grad_norm_(self.policy.parameters(), cfg['max_grad_norm'], error_if_nonfinite=True)
                    self.optimizer.step()
                    self.updates += 1
                    losses.append(float(loss.item()))
                    self.duty.finish(started)
        self.last_loss = sum(losses) / max(len(losses), 1)

    def metric(self, record):
        path = RUN / 'metrics.jsonl'
        if path.exists() and path.stat().st_size > self.config['resources']['max_metrics_mib'] * 1024 ** 2:
            replace_with_retry(path, RUN / 'metrics.previous.jsonl')
        with path.open('a', encoding='utf-8') as f:
            f.write(json.dumps({'time': time.time(), **record}) + '\n')

    def snapshot(self):
        path = RUN / f'league-{self.games:08d}.pt'
        self.torch.save(self.policy.state_dict(), path)
        paths = sorted(RUN.glob('league-*.pt'), reverse=True)
        for old in paths[self.config['resources']['league_keep']:]:
            try: old.unlink()
            except PermissionError: pass

    def evaluate(self):
        wins, draws, n = 0, 0, self.config['evaluation_games']
        for _ in range(n):
            _, winner, seat = self.play(self.corpus['validation'], opponent='random', evaluate=True)
            wins += winner == ('Learner1' if seat == 'p1' else 'Learner2')
            draws += winner is None
        self.evaluation_count += 1
        self.last_evaluation = {'opponent': 'random', 'pool': 'validation', 'games': n,
                                'wins': wins, 'draws': draws, 'score': (wins + draws / 2) / n,
                                'interpretation': 'Small diagnostic sample; no competitive-strength claim'}
        self.metric({'type': 'evaluation', 'training_games': self.games, **self.last_evaluation})

    def run(self, stress_games=0):
        try:
            self.start_bridge()
            self.prepare_corpus()
            self.checkpoint()
            self.status('validating' if stress_games else 'training', force=True)
            if stress_games:
                for game in range(stress_games):
                    self.play(self.corpus['train'], random_both=True, evaluate=True)
                    self.validation_games += 1
                    if (game + 1) % 50 == 0:
                        self.status('validating', force=True)
                        print(f'Validated {game+1}/{stress_games} local games', flush=True)
                self.status('validation_complete', force=True)
                return
            consecutive_failures = 0
            while self.games < self.config['total_training_games'] and self.decisions < self.config.get('pilot_training_decisions', 100000):
                self.controls()
                snapshots = list(RUN.glob('league-*.pt'))
                opponent = 'self'
                if snapshots and self.rng.random() < self.config['training']['historical_opponent_fraction']:
                    self.frozen.load_state_dict(self.torch.load(self.rng.choice(snapshots), map_location=self.device, weights_only=True))
                    opponent = 'historical'
                try:
                    histories, winner, seat = self.play(self.corpus['train'], opponent=opponent)
                except (RuntimeError, TimeoutError, BrokenPipeError) as exc:
                    self.failures += 1
                    consecutive_failures += 1
                    self.metric({'type': 'simulator_failure', 'message': str(exc)})
                    if consecutive_failures >= 3: raise RuntimeError('Three consecutive simulation failures; stopped for inspection') from exc
                    self.start_bridge()
                    continue
                self.update(histories, winner)
                consecutive_failures = 0
                self.games += 1
                self.metric({'type': 'training_game', 'game': self.games, 'decisions': self.decisions,
                             'winner': winner, 'opponent': opponent, 'loss': self.last_loss,
                             'updates': self.updates, 'resources': self.monitor.latest})
                if self.games % self.config['training']['snapshot_every_games'] == 0: self.snapshot()
                if self.games % self.config['evaluation_every_games'] == 0: self.evaluate()
                if self.games % 10 == 0:
                    self.checkpoint()
                    self.status('training', force=True)
                    print(f'Games {self.games}; decisions {self.decisions}; loss {self.last_loss:.4f}', flush=True)
            self.checkpoint()
            self.status('pilot_complete', 'Pilot budget reached; review metrics before scaling training', force=True)
        except InterruptedError as exc:
            self.checkpoint()
            self.status('stopped', str(exc), force=True)
        except BaseException as exc:
            try: self.checkpoint()
            except Exception: traceback.print_exc()
            self.status('failed', str(exc), force=True)
            traceback.print_exc()
            raise
        finally:
            if self.bridge: self.bridge.close()
            self.monitor.close()
            self.lock_file.close()
            self.job.close()


def main():
    parser = argparse.ArgumentParser(description='Local guarded VGC bootstrap self-play pipeline')
    parser.add_argument('command', choices=['run', 'validate', 'status', 'pause', 'resume', 'stop'])
    parser.add_argument('--games', type=int, default=100, help='Local random-game validation count')
    args = parser.parse_args()
    if args.command in ('pause', 'resume', 'stop'):
        action = {'pause': 'pause', 'resume': 'run', 'stop': 'stop'}[args.command]
        atomic_json(CONTROL, {'action': action, 'requested_at': time.time()})
        print(f'Control requested: {action}. Check status for acknowledgement.')
        return
    if args.command == 'status':
        status = latest_status(STATUS)
        if 'pid' in status:
            import psutil
            status['pid_visible_in_current_process_view'] = psutil.pid_exists(status['pid'])
            status['status_age_seconds'] = round(time.time() - status['updated_at_unix'], 1)
            status['heartbeat_fresh'] = status['status_age_seconds'] < 15
        print(json.dumps(status, indent=2))
        return
    config = load_json(CONFIG)
    if args.command == 'validate' and args.games <= 0: parser.error('--games must be positive')
    # Starting a stopped process requires an explicit launch; resume alone only wakes a running paused process.
    if read_control() == 'stop': atomic_json(CONTROL, {'action': 'run'})
    pipeline = Pipeline(config, validation_only=args.command == 'validate')
    pipeline.run(stress_games=args.games if args.command == 'validate' else 0)


if __name__ == '__main__':
    main()
