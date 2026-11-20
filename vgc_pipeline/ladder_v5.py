"""One bounded rated-ladder block using a frozen policy."""
from __future__ import annotations

import argparse
import json
import gzip
import math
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
DEFAULT_CONFIG = 'configs/ladder-20261029.json'


class ConnectionInterrupted(RuntimeError):
    pass


def records(session, mode):
    return [g for g in session['games'] if g['mode'] == mode and g['result'] in FINISHED]


def check_battle_resources(reason):
    # The system RAM reserve gates new searches. The Windows Job memory limit
    # remains enforced while the active game finishes.
    if reason and reason != 'system RAM reserve':
        raise RuntimeError('Resource guard during timed battle: ' + reason)


def corrected_probabilities(base, old, new, weight=2.0):
    if len(base)!=len(old) or len(base)!=len(new):raise ValueError('Mismatched action corrections')
    scores=[math.log(max(p,1e-30))+weight*max(-1.,min(1.,n['score']-o['score'])) for p,o,n in zip(base,old,new)]
    maximum=max(scores);values=[math.exp(x-maximum) if p>0 else 0. for x,p in zip(scores,base)]
    total=sum(values)
    if not total or not all(math.isfinite(x) for x in values):raise ValueError('Nonfinite action correction')
    return [x/total for x in values]


def run(settings, out):
    import ctypes
    import msvcrt
    import torch
    from .credential_store import read
    from .evaluate_stage2 import Evaluator
    from .model4 import Policy4
    from .resources import apply_limits, ResourceMonitor
    from .stage4 import ENCODING, packed3

    stage5 = settings.get('policy_stage', 4) == 5
    learn = settings.get('ladder_adaptation')
    model_class = Policy4
    variant = 'frozen-v4-plus-mechanics-beliefs-v5'
    if stage5:
        from .model5 import Policy5
        from .stage5 import ENCODING
        model_class = Policy5
        variant = 'stage5-ladder-adapted' if learn else 'frozen-stage5-final'
    if learn and not stage5:
        raise ValueError('Ladder adaptation requires a Stage 5 checkpoint')

    deadline = settings['deadline_unix']
    if time.time() >= deadline:
        raise RuntimeError('Authorized live window has ended; no connection made')
    if settings['concurrency'] != 1 or settings['session_kind'] != 'rated_ladder_block' or settings['format'] != 'gen9championsvgc2026regmc':
        raise ValueError('Only one rated M-C battle at a time is supported')
    out.mkdir(parents=True, exist_ok=True)
    locks = []
    bridge = monitor = job = learner = None
    awake = False
    stopped = False
    active = None
    session_path = out / 'session.json'
    session = {'games': [], 'username': settings['username'], 'settings': settings, 'started_at': time.time()}
    if session_path.exists():
        session = json.loads(session_path.read_text())
        if session['settings'] != settings:
            raise RuntimeError('Session settings changed; preserve this evaluation directory')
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
            raise TimeoutError('Rated evaluation block deadline reached')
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
                   'concurrency': 1, 'evaluated_games': len(records(session, 'search')), 'variant': variant,
                   'challenge_completed': len(records(session, 'challenge')),
                   'ladder_completed': len(records(session, 'search')),
                   'room': active, 'weights_frozen': not bool(learn), 'online_learning': bool(learn),
                   'learning': learner.progress() if learner else None,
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
        if kind == 'cancel_sent':
            return msg
        if kind == 'deadline_reached':
            raise TimeoutError('Rated evaluation block deadline reached')
        if kind == 'service_blocked':
            raise ServiceBlocked(msg['message'])
        if kind in ('eof', 'disconnected'):
            if kind == 'disconnected':
                msg = {**msg, 'message': f"Showdown WebSocket closed ({msg.get('code') or 'unknown'}): {msg.get('reason') or 'no reason supplied'}"}
            session.setdefault('connection_events', []).append({**msg, 'at': time.time()})
            raise ConnectionInterrupted(msg.get('message', kind))
        if kind in ('fatal', 'battle_error'):
            raise RuntimeError(msg.get('message', kind))
        if kind == 'socket_error':
            session.setdefault('connection_events', []).append({**msg, 'at': time.time()})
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
        if kind in ('logged_in', 'account_state', 'account_activity'):
            raise ConnectionInterrupted('Showdown did not confirm ' + kind)
        raise TimeoutError('Showdown did not confirm ' + kind)

    def learn_between_games(flush=False):
        if learner is None or control() != 'run' or monitor.reason:
            return
        for batch in learner.batches(check, flush):
            if control() != 'run' or monitor.reason:
                break
            status('learning')
            learner.fit(batch, check)
        session['learning'] = learner.progress()

    def wait_for_clear_matchmaking():
        while time.time() < settings['queue_until_unix'] and control() == 'run':
            bridge.send({'type': 'query_activity'})
            activity = wait_for('account_activity', 15)
            if not activity.get('games') and activity.get('searching') == []:
                return True
            until = time.monotonic() + 5
            while time.monotonic() < until and control() == 'run':
                status('waiting_for_previous_battle', server_games=activity.get('games'))
                receive()
        return False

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
            raise RuntimeError('Checkpoint encoding mismatch for ' + variant)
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
        session['model_variant'] = ('Stage 5 ladder adaptation' if learn else 'Frozen Stage 5 Final' if stage5 else
                                    'Frozen Stage 4 + mechanics/beliefs v5 correction (experimental, no weight updates)')
        job = apply_limits(cfg['resources'])
        torch.set_num_threads(2)
        torch.set_num_interop_threads(1)
        monitor = ResourceMonitor(cfg['resources'], ROOT)
        monitor.start()
        model = model_class(cfg['model']).to(device).eval()
        model.load_state_dict(saved['policy'])
        model.requires_grad_(False)
        parameters = Evaluator.model_digest(model)
        sources = ['vgc_pipeline/ladder_v5.py', 'vgc_pipeline/live_reporting4.py', 'tools/live_v5.cjs',
                   'tools/mechanics_v5.cjs', 'tools/tactics_v5.cjs', 'tools/beliefs_v5.cjs']
        if stage5:
            sources.append('tools/live_stage5_features.cjs')
        if learn:
            sources.append('vgc_pipeline/ladder_adaptation.py')
        manifest = {'settings': settings, 'encoding': ENCODING, 'checkpoint_decisions': saved['decisions'],
                    'checkpoint_learner_decisions': saved['learner_decisions'], 'teams': session['teams'],
                    'team_sha256': [digest(p) for p in team_paths],
                    'sources': {p: digest(ROOT / p) for p in sources},
                    'guardrails': cfg['resources'], 'windows_limits': job.verified,
                    'usage_priors_sha256': digest(ROOT / settings['usage_priors_path']),
                    'inference_device': device, 'gpu_compute': False, 'connection': 'Local Python and Node; direct Showdown HTTPS/WebSocket'}
        previous = out / 'manifest.json'
        if previous.exists() and json.loads(previous.read_text()) != manifest:
            raise RuntimeError('Live session manifest changed')
        atomic_json(previous, manifest)
        if learn:
            from .ladder_adaptation import LadderAdaptation

            learner = LadderAdaptation(torch, model, settings, ROOT, out, ENCODING, saved['config'])
            status('learning')
            learn_between_games(flush=True)
            learner.save()
            save()
        del saved
        for number, t in enumerate(teams, 1):
            (out / f'team-{number}-{t["id"]}.txt').write_text(t['export'] + '\n', encoding='utf-8')
        if not ctypes.windll.kernel32.SetThreadExecutionState(0x80000001):
            raise RuntimeError('Could not keep system awake for this live window')
        awake = True
        password = read()
        env = {**os.environ, 'SHOWDOWN_PASSWORD': password}
        bridge = Bridge(cfg['node'], ROOT, out / 'transport.log', script='tools/live_v5.cjs', env=env)
        del password
        env.pop('SHOWDOWN_PASSWORD', None)
        status('connecting')
        bridge.send({'type': 'connect', 'username': settings['username'], 
                     'mode': 'stage5-ladder-window', 'deadlineUnix': deadline, 'challengeLimit': 100000,
                     'policyStage': 5 if stage5 else 4, 'recoverConnections': bool(settings.get('recover_connections'))})
        wait_for('logged_in', 40)
        bridge.send({'type': 'query_account'})
        account = wait_for('account_state', 15)
        if account.get('group') not in (' ', '+', '%', '@', '*', '&', '~', '#', '§', '☆', '★'):
            raise ServiceBlocked('Account/connection restriction; no battle queued')
        session['connection_check'] = {'group': account['group'], 'checked_at': time.time()}
        save()
        cooldown_until = 0
        while time.time() < settings['queue_until_unix']:
            check()
            while control() == 'pause' or monitor.reason or time.monotonic() < cooldown_until:
                status('paused_resource' if monitor.reason else 'paused' if control() == 'pause' else 'cooldown', reason=monitor.reason)
                receive()
            if time.time() >= settings['queue_until_unix']: break
            mode = 'search'
            team = teams[len(session['games']) % len(teams)]
            bridge.send({'type': 'validate_team', 'team': team['packed']})
            wait_for('team_validated', 15)
            # An old battle can still be active on Showdown after reconnecting.
            if settings.get('recover_connections') and not wait_for_clear_matchmaking():
                continue
            check()
            if monitor.reason or control() == 'pause' or time.time() >= settings['queue_until_unix']:
                continue
            entry = {'mode': mode, 'result': 'pending', 'requested_at': time.time(), 'team_id': team['id'], 'team_title': team['title']}
            session['games'].append(entry)
            save()
            bridge.send({'type': mode, 'team': team['packed']})
            status('searching')
            acceptance_deadline = time.monotonic() + min(settings['search_timeout_seconds'],
                                                        max(0, settings['queue_until_unix'] - time.time()))
            hidden = torch.zeros(1, model.hidden, device=device)
            previous_hidden = None
            torch.manual_seed(settings['seed'] + len(session['games']))
            requests = turn = 0
            progress.update(turn=0, requests=0)
            while True:
                if not active and (time.monotonic() >= acceptance_deadline or control() == 'pause'):
                    confirmed = bool(settings.get('recover_connections'))
                    bridge.send({'type': 'cancel', 'confirmed': confirmed})
                    # Consume any battle that raced the cancellation before scheduling again.
                    raced = None
                    until = time.monotonic() + (15 if confirmed else 2)
                    cleared = not confirmed
                    while time.monotonic() < until:
                        msg = receive()
                        if msg and msg['type'] == 'battle_started':
                            raced = msg
                            break
                        if confirmed and msg and msg['type'] == 'account_activity' and not msg.get('games') and msg.get('searching') == []:
                            cleared = True
                            break
                    if raced is None:
                        if not cleared:
                            raise ConnectionInterrupted('Showdown did not confirm the search was cancelled')
                        entry.update(result='search_paused' if control() == 'pause' else 'search_timeout', ended_at=time.time())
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
                    entry.update(room=active, opponent=opponent, started_at=time.time(), known_bot=opponent.lower() in settings['known_bot_accounts'], opponent_class='known_bot' if opponent.lower() in settings['known_bot_accounts'] else 'unclassified')
                    save()
                    status('playing', mode=mode)
                elif kind == 'battle_event':
                    with (out / (msg['room'] + '.log')).open('a', encoding='utf-8') as f:
                        f.write(msg['line'] + '\n')
                elif kind == 'choice_unavailable':
                    entry['unavailable_choices'] = entry.get('unavailable_choices', 0) + 1
                    if stage5 and previous_hidden is not None:
                        hidden = previous_hidden
                elif kind == 'request':
                    if msg['room'] != active:
                        raise RuntimeError('Unexpected live request room')
                    reason = monitor.reason
                    check_battle_resources(reason)
                    if reason == 'system RAM reserve':
                        entry['requests_below_ram_reserve'] = entry.get('requests_below_ram_reserve', 0) + 1
                    if len(msg['observation']) != cfg['model']['observation_dim'] or any(len(a) != cfg['model']['action_dim'] for a in msg['actions']):
                        raise RuntimeError('Live feature dimension mismatch for ' + variant)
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
                        previous_hidden=hidden.clone()
                        dist, value, hidden = model.forward_batch(obs, actions, hidden, mask, classes)
                        base_probabilities=dist.probs[0].tolist()
                        if stage5:
                            behavior = base_probabilities
                            index = int(dist.sample().item())
                        else:
                            behavior = corrected_probabilities(base_probabilities, msg['tactical'],
                                                               msg['tactical_corrected'], settings['correction_weight'])
                            index = int(torch.distributions.Categorical(probs=torch.tensor(behavior)).sample().item())
                        probability = float(dist.probs[0, index].item())
                    bridge.send({'type': 'choose', 'room': active, 'id': msg['id'], 'index': index})
                    with gzip.open(out / (active+'-trajectories.jsonl.gz'),'at',encoding='utf-8') as trace:
                        trace.write(json.dumps({'request':msg,'previous_hidden':previous_hidden[0].tolist(),'value':float(value.item()),'selected_index':index,'base_probabilities':base_probabilities,'behavior_probabilities':behavior,'checkpoint_sha256':settings['checkpoint_sha256'],'variant':variant})+'\n')
                    with (out / (active + '-decisions.jsonl')).open('a', encoding='utf-8') as f:
                        f.write(json.dumps({'id': msg['id'], 'turn': msg['turn'], 'phase': msg['phase'],
                                            'choice': msg['choices'][index], 'policy_probability': probability,
                                            'behavior_probability':behavior[index], 'base_top_choice':msg['choices'][max(range(len(base_probabilities)),key=base_probabilities.__getitem__)], 'beliefs':msg['beliefs'], 'mechanics_audit':msg['mechanics_audit'], 'inference_seconds': time.monotonic() - began}) + '\n')
                elif kind == 'end':
                    if msg['room'] != active:
                        raise RuntimeError('Unexpected live result room')
                    winner = msg['winner']
                    result = 'draw' if winner is None else 'win' if winner.lower() == settings['username'].lower() else 'loss'
                    entry.update(result=result, winner=winner, turns=turn, requests=requests, ended_at=time.time())
                    active = None
                    break
            save()
            if entry['result'] in FINISHED:
                learn_between_games()
            status('between_games')
            print(json.dumps({'mode': mode, 'result': entry['result'], 'room': entry.get('room'),
                              'challenge_completed': len(records(session, 'challenge')), 'ladder_completed': len(records(session, 'search'))}), flush=True)
            cooldown_until = time.monotonic() + settings['between_games_seconds']
        learn_between_games(flush=True)
        session['ended_at'] = time.time()
        session['end_reason'] = 'Rated block finished queuing; no active battle remains'
        save()
        status('complete', completed_games=len(records(session, 'search')))
        report()
    except BaseException as exc:
        if bridge and not isinstance(exc, ConnectionInterrupted):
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
        state = ('window_complete' if deadline_stop else 'stopped' if isinstance(exc, InterruptedError) else
                 'blocked_external' if isinstance(exc, ServiceBlocked) else
                 'connection_interrupted' if isinstance(exc, (ConnectionInterrupted, BrokenPipeError)) else 'failed')
        status(state, reason=reason)
        if not deadline_stop and not isinstance(exc, InterruptedError):
            raise
    finally:
        if bridge:
            bridge.close()
        if monitor:
            monitor.close()
        if 'parameters' in locals():
            unchanged = digest(checkpoint) == settings['checkpoint_sha256'] and Evaluator.model_digest(model) == parameters
            atomic_json(out / 'integrity.json', {'file_and_memory_weights_unchanged': unchanged,
                        'base_checkpoint_unchanged': digest(checkpoint) == settings['checkpoint_sha256'],
                        'checked_at': time.time()})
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
