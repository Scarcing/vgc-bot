"""Frozen Stage 4: three serial pokefanx0 challenges with three distinct curated teams."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import queue
import signal
import sys
import time
import traceback

from .bridge import Bridge
from .evaluate import digest
from .live import ServiceBlocked
from .storage import atomic_json, latest_status
from .live_reporting4 import observed_status, write_report

ROOT = Path(__file__).resolve().parents[1]
FINISHED = {'win', 'loss', 'draw'}
DEFAULT_CONFIG = 'configs/pokefanx0-20261029.json'


def records(session, mode):
    return [g for g in session['games'] if g['mode'] == mode and g['result'] in FINISHED]


def next_mode(session, target, now, next_challenge_at):
    return 'challenge' if len(records(session, 'challenge')) < target and now >= next_challenge_at else 'search'


def run(settings, out):
    import ctypes
    import msvcrt
    import torch
    from .credential_store import read
    from .evaluate_stage2 import Evaluator
    from .model4 import Policy4
    from .resources import apply_limits, ResourceMonitor
    from .stage4 import ENCODING, packed3

    deadline = settings['deadline_unix']
    if time.time() >= deadline:
        raise RuntimeError('Authorized live window has ended; no connection made')
    if settings['concurrency'] != 1 or settings['target_challenge_games'] != 3 or settings['maximum_challenge_requests'] != 3 or len(settings['team_paths']) != 3:
        raise ValueError('This session requires exactly three serial challenge requests and three distinct teams')
    if settings['opponent'] != 'pokefanx0' or settings['format'] != 'gen9championsvgc2026regmc':
        raise ValueError('Unexpected target or format')
    out.mkdir(parents=True, exist_ok=True)
    locks = []
    bridge = monitor = job = None
    awake = False
    stopped = False
    active = None
    session_path = out / 'session.json'
    session = {'games': [], 'username': settings['username'], 'settings': settings, 'started_at': time.time()}
    if session_path.exists():
        session = json.loads(session_path.read_text())
        if session['settings'] != settings:
            raise RuntimeError('Session settings changed; preserve this evaluation directory')
        if len(session['games']) >= 3:
            raise RuntimeError('All three authorized challenge requests already consumed; no connection made')
        if any(g['result'] == 'pending' for g in session['games']):
            raise RuntimeError('Interrupted pending game requires review before reconnecting')

    def on_signal(*_):
        nonlocal stopped
        stopped = True

    signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)

    def control():
        try:
            return json.loads((out / 'control.json').read_text()).get('action', 'run')
        except (FileNotFoundError, json.JSONDecodeError):
            return 'run'

    def check():
        if time.time() >= deadline:
            raise TimeoutError('Bounded challenge session deadline reached')
        if stopped or control() == 'stop':
            raise InterruptedError('Live stop requested')

    last_status = 0.
    last_report = 0.
    progress = {"turn": 0, "requests": 0}

    def status(state, **extra):
        nonlocal last_status, last_report
        last_status = time.monotonic()
        payload = {'state': state, 'pid': os.getpid(), 'updated_at_unix': time.time(),
                   'deadline_unix': deadline, 'deadline_local': settings['deadline_local'],
                   'concurrency': 1, 'target_challenge_games': 3, 'maximum_challenge_requests': 3, 'challenges_sent': len(session['games']),
                   'challenge_completed': len(records(session, 'challenge')),
                   'ladder_completed': len(records(session, 'search')),
                   'room': active, 'weights_frozen': True, 'online_learning': False,
                   'choice_delay_seconds': [5, 15], 'timer_after_seconds': 3,
                   'resources': monitor.latest if monitor else {}, 'inference_device': 'cpu', **progress, **extra}
        try:
            atomic_json(out / 'status.json', payload, timeout=.3)
        except OSError:
            atomic_json(out / 'status-fallback.json', payload, timeout=.3)
        if time.monotonic() - last_report >= 10:
            write_report(out, session, payload)
            last_report = time.monotonic()

    def report():
        write_report(out, session)

    def save():
        atomic_json(session_path, session)
        report()

    def receive(timeout=.25):
        check()
        try:
            msg = bridge.messages.get(timeout=timeout)
        except queue.Empty:
            if time.monotonic() - last_status >= 2:
                status('playing' if active else 'waiting', action=control())
            return None
        kind = msg['type']
        if kind == 'deadline_reached':
            raise TimeoutError('Bounded challenge session deadline reached')
        if kind == 'service_blocked':
            raise ServiceBlocked(msg['message'])
        if kind in ('fatal', 'eof', 'disconnected', 'battle_error'):
            raise RuntimeError(msg.get('message', kind))
        if kind in ('notice', 'opponent_notice'):
            session.setdefault('notices', []).append({'at': time.time(), 'message': msg['message']})
            save()
        if kind in ('choice_sent', 'choice_scheduled', 'timer_requested'):
            with (out / 'timing.jsonl').open('a', encoding='utf-8') as f:
                f.write(json.dumps(msg) + '\n')
        if kind == 'rating_update':
            entry = next((g for g in reversed(session['games']) if g.get('room') == msg['room']), None)
            if entry:
                entry.setdefault('rating_updates', []).append(msg['message'])
                save()
        if time.monotonic() - last_status >= 2:
            status('playing' if active else 'waiting', action=control())
        return msg

    def wait_for(kind, seconds):
        until = time.monotonic() + seconds
        while time.monotonic() < until:
            msg = receive()
            if msg and msg['type'] == kind:
                return msg
        raise TimeoutError('Showdown did not confirm ' + kind)

    try:
        # User-scoped cross-session mutex also prevents two copies of this runner.
        kernel = ctypes.WinDLL('kernel32', use_last_error=True)
        kernel.CreateMutexW.argtypes = [ctypes.c_void_p, ctypes.c_int, ctypes.c_wchar_p]
        kernel.CreateMutexW.restype = ctypes.c_void_p
        mutex = kernel.CreateMutexW(None, False, 'Local\\vgc-bot-babayagarte-live')
        if not mutex or ctypes.get_last_error() == 183:
            raise RuntimeError('Another live runner holds this account mutex')
        train = ROOT / settings['training_directory']
        for path in (train / 'run.lock', out / 'run.lock'):
            lock = path.open('a+b')
            lock.seek(0)
            msvcrt.locking(lock.fileno(), msvcrt.LK_NBLCK, 1)
            locks.append(lock)
        checkpoint = train / settings['checkpoint']
        if digest(checkpoint) != settings['checkpoint_sha256']:
            raise RuntimeError('Frozen checkpoint hash mismatch')
        implementation = json.loads((train / 'implementation.json').read_text())
        if any(digest(ROOT / name) != sha for name, sha in implementation['source_sha256'].items()):
            raise RuntimeError('Training implementation fingerprint changed')
        saved = torch.load(checkpoint, map_location='cpu', weights_only=False)
        if saved['encoding'] != ENCODING:
            raise RuntimeError('Stage 4 encoding mismatch')
        cfg = json.loads(json.dumps(saved['config']))
        device = 'cpu'
        cfg['resources'].update(job_memory_gib=4, cpu_hard_cap_percent=25, cpu_affinity_fraction=.25, torch_threads=2)
        # CPU inference performs no CUDA work; the global driver cap is reported, not changed.
        cfg['resources'].pop('gpu_power_limit_w', None)
        team_paths = [ROOT / p for p in settings['team_paths']]
        teams = [json.loads(p.read_text()) for p in team_paths]
        if len({t['packed'] for t in teams}) != 3 or len({t['family'] for t in teams}) != 3:
            raise RuntimeError('Three distinct team compositions are required')
        team = teams[0]
        session['teams'] = [{'id': t['id'], 'title': t['title'], 'family': t['family'], 'paste': t['paste']} for t in teams]
        job = apply_limits(cfg['resources'])
        torch.set_num_threads(2)
        torch.set_num_interop_threads(1)
        monitor = ResourceMonitor(cfg['resources'], ROOT)
        monitor.start()
        model = Policy4(cfg['model']).to(device).eval()
        model.load_state_dict(saved['policy'])
        model.requires_grad_(False)
        parameters = Evaluator.model_digest(model)
        manifest = {'settings': settings, 'encoding': ENCODING, 'checkpoint_decisions': saved['decisions'],
                    'checkpoint_learner_decisions': saved['learner_decisions'], 'teams': session['teams'],
                    'team_sha256': [digest(p) for p in team_paths],
                    'sources': {p: digest(ROOT / p) for p in ['vgc_pipeline/challenge_batch4.py', 'vgc_pipeline/live_reporting4.py', 'vgc_pipeline/live_window4.py', 'tools/challenge_batch4.cjs']},
                    'guardrails': cfg['resources'], 'windows_limits': job.verified,
                    'inference_device': device, 'gpu_compute': False, 'connection': 'Local Python and Node; direct Showdown HTTPS/WebSocket'}
        previous = out / 'manifest.json'
        if previous.exists() and json.loads(previous.read_text()) != manifest:
            raise RuntimeError('Live session manifest changed')
        atomic_json(previous, manifest)
        for number, t in enumerate(teams, 1):
            (out / f'team-{number}-{t["id"]}.txt').write_text(t['export'] + '\n', encoding='utf-8')
        if not ctypes.windll.kernel32.SetThreadExecutionState(0x80000001):
            raise RuntimeError('Could not keep system awake for this live window')
        awake = True
        password = read()
        env = {**os.environ, 'SHOWDOWN_PASSWORD': password}
        bridge = Bridge(cfg['node'], ROOT, out / 'transport.log', script='tools/challenge_batch4.cjs', env=env)
        del password
        env.pop('SHOWDOWN_PASSWORD', None)
        status('connecting')
        bridge.send({'type': 'connect', 'username': settings['username'], 'opponent': 'pokefanx0',
                     'mode': 'stage4-challenge-batch', 'deadlineUnix': deadline, 'challengeLimit': 3})
        wait_for('logged_in', 40)
        bridge.send({'type': 'query_account'})
        account = wait_for('account_state', 15)
        if account.get('group') not in (' ', '+', '%', '@', '*', '&', '~', '#', '§', '☆', '★'):
            raise ServiceBlocked('Account/connection restriction; no battle queued')
        session['connection_check'] = {'group': account['group'], 'checked_at': time.time()}
        save()
        next_challenge_at = 0
        cooldown_until = 0
        while len(session['games']) < 3:
            check()
            while control() == 'pause' or monitor.reason or time.monotonic() < cooldown_until:
                status('paused_resource' if monitor.reason else 'paused' if control() == 'pause' else 'cooldown', reason=monitor.reason)
                receive()
            mode = 'challenge'
            team = teams[len(session['games'])]
            bridge.send({'type': 'validate_team', 'team': team['packed']})
            wait_for('team_validated', 15)
            entry = {'mode': mode, 'result': 'pending', 'requested_at': time.time(), 'team_id': team['id'], 'team_title': team['title'], 'opponent': settings['opponent']}
            session['games'].append(entry)
            save()
            bridge.send({'type': mode, 'team': team['packed']})
            status('waiting_for_acceptance' if mode == 'challenge' else 'searching')
            acceptance_deadline = time.monotonic() + settings['challenge_timeout_seconds' if mode == 'challenge' else 'search_timeout_seconds']
            hidden = torch.zeros(1, model.hidden, device=device)
            torch.manual_seed(settings['seed'] + len(session['games']))
            requests = turn = 0
            progress.update(turn=0, requests=0)
            while True:
                if not active and time.monotonic() >= acceptance_deadline:
                    bridge.send({'type': 'cancel'})
                    # Consume any battle that raced the cancellation before scheduling again.
                    raced = None
                    until = time.monotonic() + 2
                    while time.monotonic() < until:
                        msg = receive()
                        if msg and msg['type'] == 'battle_started':
                            raced = msg
                            break
                    if raced is None:
                        entry.update(result='unaccepted_or_busy' if mode == 'challenge' else 'search_timeout', ended_at=time.time())
                        if mode == 'challenge':
                            next_challenge_at = time.time() + settings['challenge_cooldown_seconds']
                        break
                    msg = raced
                else:
                    msg = receive()
                if not msg:
                    continue
                kind = msg['type']
                if kind == 'battle_started':
                    if active:
                        raise RuntimeError('Concurrent live battle rejected')
                    active = msg['room']
                    opponent = next(name for name in msg['players'].values() if name.lower() != settings['username'].lower())
                    entry.update(room=active, opponent=opponent, started_at=time.time())
                    save()
                    status('playing', mode=mode)
                elif kind == 'battle_event':
                    with (out / (msg['room'] + '.log')).open('a', encoding='utf-8') as f:
                        f.write(msg['line'] + '\n')
                elif kind == 'choice_unavailable':
                    entry['unavailable_choices'] = entry.get('unavailable_choices', 0) + 1
                elif kind == 'request':
                    if msg['room'] != active:
                        raise RuntimeError('Unexpected live request room')
                    if monitor.reason:
                        raise RuntimeError('Resource guard during timed battle: ' + monitor.reason)
                    if len(msg['observation']) != cfg['model']['observation_dim'] or any(len(a) != cfg['model']['action_dim'] for a in msg['actions']):
                        raise RuntimeError('Live Stage 4 feature dimension mismatch')
                    requests += 1
                    turn = max(turn, msg['turn'])
                    progress.update(turn=turn, requests=requests)
                    if requests > cfg['max_requests_per_game']:
                        raise RuntimeError('Live request ceiling reached')
                    began = time.monotonic()
                    with torch.inference_mode():
                        obs, actions, mask, classes = packed3(torch, [msg], device)
                        if not torch.isfinite(obs).all() or not torch.isfinite(actions).all():
                            raise RuntimeError('Nonfinite live features')
                        dist, _, hidden = model.forward_batch(obs, actions, hidden, mask, classes)
                        index = int(dist.sample().item())
                        probability = float(dist.probs[0, index].item())
                    bridge.send({'type': 'choose', 'room': active, 'id': msg['id'], 'index': index})
                    with (out / (active + '-decisions.jsonl')).open('a', encoding='utf-8') as f:
                        f.write(json.dumps({'id': msg['id'], 'turn': msg['turn'], 'phase': msg['phase'],
                                            'choice': msg['choices'][index], 'policy_probability': probability,
                                            'inference_seconds': time.monotonic() - began}) + '\n')
                elif kind == 'end':
                    if msg['room'] != active:
                        raise RuntimeError('Unexpected live result room')
                    winner = msg['winner']
                    result = 'draw' if winner is None else 'win' if winner.lower() == settings['username'].lower() else 'loss'
                    entry.update(result=result, winner=winner, turns=turn, requests=requests, ended_at=time.time())
                    active = None
                    if mode == 'challenge':
                        next_challenge_at = time.time() + settings['challenge_cooldown_seconds']
                    break
            save()
            status('between_games')
            print(json.dumps({'mode': mode, 'result': entry['result'], 'room': entry.get('room'),
                              'challenge_completed': len(records(session, 'challenge')), 'ladder_completed': len(records(session, 'search'))}), flush=True)
            cooldown_until = time.monotonic() + settings['between_games_seconds']
        session['ended_at'] = time.time()
        session['end_reason'] = 'All three authorized challenge requests were sent'
        save()
        status('complete', completed_games=len(records(session, 'challenge')))
        report()
    except BaseException as exc:
        if bridge:
            try:
                bridge.send({'type': 'cancel'})
                if active:
                    bridge.send({'type': 'forfeit'})
                    time.sleep(.5)
            except Exception:
                pass
        reason = str(exc)
        deadline_stop = time.time() >= deadline
        if session['games'] and session['games'][-1]['result'] == 'pending':
            session['games'][-1].update(result='deadline_forfeit' if deadline_stop and active else 'stopped' if deadline_stop or isinstance(exc, InterruptedError) else 'aborted_infrastructure',
                                        error=reason, ended_at=time.time())
        session['ended_at'] = time.time()
        session['end_reason'] = reason
        save()
        status('window_complete' if deadline_stop else 'stopped' if isinstance(exc, InterruptedError) else 'blocked_external' if isinstance(exc, ServiceBlocked) else 'failed', reason=reason)
        if not deadline_stop and not isinstance(exc, InterruptedError):
            raise
    finally:
        if bridge:
            bridge.close()
        if monitor:
            monitor.close()
        if 'parameters' in locals():
            unchanged = digest(checkpoint) == settings['checkpoint_sha256'] and Evaluator.model_digest(model) == parameters
            atomic_json(out / 'integrity.json', {'file_and_memory_weights_unchanged': unchanged, 'checked_at': time.time()})
        if awake:
            ctypes.windll.kernel32.SetThreadExecutionState(0x80000000)
        for lock in locks:
            lock.close()
        if job:
            job.close()


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('command', choices=['run', 'status', 'pause', 'resume', 'stop'], nargs='?', default='status')
    p.add_argument('--config', default=DEFAULT_CONFIG)
    args = p.parse_args()
    settings = json.loads((ROOT / args.config).read_text())
    out = (ROOT / settings['run_directory']).resolve()
    out.relative_to(ROOT)
    if args.command == 'status':
        state = observed_status(out)
        if (out / 'session.json').exists():
            write_report(out, json.loads((out / 'session.json').read_text()), state)
        print(json.dumps(state, indent=2))
    elif args.command in ('pause', 'resume', 'stop'):
        atomic_json(out / 'control.json', {'action': 'run' if args.command == 'resume' else args.command})
        print('Control saved:', args.command)
    else:
        run(settings, out)


if __name__ == '__main__':
    code = 0
    try:
        main()
    except BaseException:
        traceback.print_exc()
        code = 1
    sys.stdout.flush()
    sys.stderr.flush()
    if 'torch' in sys.modules:
        os._exit(code)
    sys.exit(code)
