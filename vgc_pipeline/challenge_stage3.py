"""Three sequential live M-C games against mikumiku37 with frozen stage-three weights."""
from __future__ import annotations

import argparse
import hashlib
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
from .stage3 import ENCODING, packed3
from .storage import atomic_json,latest_status

ROOT=Path(__file__).resolve().parents[1]
FINISHED={'win','loss','draw'}


def completed_games(session):
    return sum(a.get('result') in FINISHED for a in session.get('attempts',[]))


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['run','status','stop'],default='status',nargs='?')
    parser.add_argument('--config',default='configs/stage3-live-evaluation.json')
    parser.add_argument('--username',default=os.environ.get('SHOWDOWN_USERNAME','babayagarte'))
    parser.add_argument('--password-prompt',action='store_true')
    parser.add_argument('--password-stdin',action='store_true')
    parser.add_argument('--recheck-connection',action='store_true')
    args=parser.parse_args()
    settings=json.loads((ROOT/args.config).read_text())
    out=(ROOT/settings['run_directory']).resolve();out.relative_to(ROOT)
    if args.command=='status': print(json.dumps(latest_status(out/'status.json'),indent=2));return
    if args.command=='stop': atomic_json(out/'control.json',{'action':'stop'});print('Stop requested');return
    if settings['opponent']!='mikumiku37' or settings['format']!='gen9championsvgc2026regmc' or settings['maximum_completed_games']!=3 or settings['concurrency']!=1:
        raise RuntimeError('This authorized session is exactly three serial M-C games against mikumiku37')
    out.mkdir(parents=True,exist_ok=True)
    session_path=out/'session.json'
    prior=json.loads(session_path.read_text()) if session_path.exists() else None
    if prior and completed_games(prior)>=3:
        print('All three games already completed. No connection made.');return
    if prior and len(prior['attempts'])>=settings['maximum_challenge_requests']:
        print('Bounded retry allowance exhausted. No connection made.');return
    if prior and prior.get('service_blocked') and not args.recheck_connection:
        print('Prior service restriction remains unresolved. No connection made.');return
    if prior and any(a.get('result')=='pending' for a in prior['attempts']):
        raise RuntimeError('An interrupted live attempt needs review before restarting; no connection made')
    if args.password_prompt:
        import getpass
        password=getpass.getpass('Showdown password (hidden): ')
    elif args.password_stdin:
        password=sys.stdin.readline().rstrip('\r\n')
    else:
        from .credential_store import read
        password=read()
    if not password: raise RuntimeError('Provide a runtime password; no credentials are stored')
    import torch
    import msvcrt
    from .resources import apply_limits,ResourceMonitor,DutyCycle
    from .model3 import Policy3 as Policy
    train=ROOT/settings['training_directory']
    locks=[]
    for path in (train/'run.lock',out/'run.lock'):
        lock=path.open('a+b');lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1);locks.append(lock)
    checkpoint=train/settings['checkpoint']
    if digest(checkpoint)!=settings['checkpoint_sha256']: raise RuntimeError('Frozen checkpoint changed')
    saved=torch.load(checkpoint,map_location='cpu',weights_only=False)
    if saved['encoding']!=ENCODING: raise RuntimeError('Live encoder/checkpoint mismatch')
    cfg=saved['config']
    implementation=json.loads((train/'implementation.json').read_text())
    if any(digest(ROOT/name)!=value for name,value in implementation['source_sha256'].items()):
        raise RuntimeError('Training encoder implementation changed')
    corpus_fingerprint=digest(train/'corpus.json')
    team_path=ROOT/settings['team_path'];team=json.loads(team_path.read_text())
    validation=json.loads((ROOT/'artifacts/stage2/corpus.json').read_text())['validation']
    if not any(x['packed']==team['packed'] for x in validation): raise RuntimeError('Expected curated validation benchmark team')
    job=apply_limits(cfg['resources'])
    torch.set_num_threads(cfg['resources']['torch_threads']);torch.set_num_interop_threads(1)
    torch.cuda.set_per_process_memory_fraction(cfg['resources']['torch_vram_gib']*1024**3/torch.cuda.get_device_properties(0).total_memory)
    monitor=ResourceMonitor(cfg['resources'],ROOT);monitor.start()
    duty=DutyCycle(cfg['resources']['gpu_work_duty_fraction'])
    model=Policy(cfg['model']).cuda().eval();model.load_state_dict(saved['policy']);model.requires_grad_(False)
    from .evaluate_stage2 import Evaluator
    parameter_digest=Evaluator.model_digest(model)
    fingerprint={'checkpoint':digest(checkpoint),'team':digest(team_path),'transport':digest(ROOT/'tools/challenge_stage3.cjs')}
    manifest={'settings':settings,'encoding':ENCODING,'fingerprints':fingerprint,'team_id':team['id'],'team_title':team['title'],
        'team_paste':team['paste'],'checkpoint':checkpoint.name,'training_decisions':saved['decisions'],'username':args.username,
        'connection':'Local Node HTTPS login and direct Showdown WebSocket; no routing changes',
        'external_rating_inference':False}
    if (out/'manifest.json').exists() and json.loads((out/'manifest.json').read_text())!=manifest:
        raise RuntimeError('Live session manifest changed; preserve this session and use a new directory')
    atomic_json(out/'manifest.json',manifest)
    session=prior or {'opponent':settings['opponent'],'maximum_completed_games':3,'maximum_challenge_requests':settings['maximum_challenge_requests'],
        'concurrency':1,'attempts':[],'checkpoint_sha256':fingerprint['checkpoint'],'team_id':team['id']}
    atomic_json(session_path,session)
    (out/'team.txt').write_text(team['export']+'\n',encoding='utf-8')
    env={**os.environ,'SHOWDOWN_PASSWORD':password}
    bridge=Bridge(cfg['node'],ROOT,out/'transport.log',script='tools/challenge_stage3.cjs',env=env)
    del password;env.pop('SHOWDOWN_PASSWORD',None)
    began=time.monotonic();active_room=None;last_status=0;stop=False
    def stop_signal(*_):
        nonlocal stop
        stop=True
    signal.signal(signal.SIGINT,stop_signal);signal.signal(signal.SIGTERM,stop_signal)

    def status(state,**extra):
        nonlocal last_status
        last_status=time.monotonic()
        payload={'state':state,'pid':os.getpid(),'updated_at_unix':time.time(),'completed_games':completed_games(session),
            'target_games':3,'challenges_requested':len(session['attempts']),'opponent':settings['opponent'],'team_id':team['id'],
            'resources':monitor.latest,'guardrails':cfg['resources'],'effective_windows_limits':job.verified,**extra}
        try: atomic_json(out/'status.json',payload,timeout=.3)
        except OSError:
            try: atomic_json(out/'status-fallback.json',payload,timeout=.3)
            except OSError: pass

    def report():
        lines=['# Stage-three live evaluation against mikumiku37','',f"Team: {team['title']} ([Poképaste]({team['paste']})); all three games use this same published team and its complete stat-point spreads.",
            '',f'Frozen checkpoint: `{checkpoint.name}`. Format: closed-sheet Champions M-C Bo1. One challenge/battle at a time.',
            '','| Attempt | Result | Room | Decisions | Unavailable choices | Max inference |','| --- | --- | --- | --- | --- | --- |']
        for a in session['attempts']:
            room=a.get('room');link=f'[{room}](https://play.pokemonshowdown.com/{room})' if room else '—'
            lines.append(f"| {a['attempt']} | {a['result']} | {link} | {a.get('requests','—')} | {a.get('unavailable_choices','—')} | {a.get('max_inference_seconds',0):.3f} s |")
        lines+=['',f"Completed record: {sum(a.get('result')=='win' for a in session['attempts'])} wins, {sum(a.get('result')=='draw' for a in session['attempts'])} draws, {sum(a.get('result')=='loss' for a in session['attempts'])} losses.",
            '','Busy/unaccepted challenges and infrastructure failures are recorded separately from competitive results. Three games against one opponent/team matchup do not establish a ladder rating.',
            'No public replay is uploaded automatically; local player-visible transcripts and decision logs are retained here.']
        (out/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')

    def check_deadline():
        if stop: raise InterruptedError('Live stop requested')
        try:
            if json.loads((out/'control.json').read_text()).get('action')=='stop': raise InterruptedError('Live stop requested')
        except FileNotFoundError: pass
        if time.monotonic()-began>settings['session_limit_seconds']: raise TimeoutError('Live session deadline reached')

    def receive(timeout=1):
        check_deadline()
        try: msg=bridge.messages.get(timeout=timeout)
        except queue.Empty: return None
        if msg['type']=='service_blocked': raise ServiceBlocked(msg['message'])
        if msg['type'] in ('fatal','eof','disconnected','battle_error'): raise RuntimeError(msg.get('message',msg['type']))
        return msg

    def wait_for(kind,seconds):
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            msg=receive()
            if msg and msg['type']==kind: return msg
            if msg and msg['type']=='notice': print('Showdown notice:',msg['message'],flush=True)
        raise TimeoutError(f'Showdown did not send {kind} within {seconds} seconds')

    try:
        status('connecting')
        bridge.send({'type':'connect','username':args.username,'opponent':settings['opponent'],'mode':'direct-challenge','encoding':'structured-v3',
            'challengeLimit':settings['maximum_challenge_requests']-len(session['attempts'])})
        wait_for('logged_in',40)
        status('checking_connection_restrictions');bridge.send({'type':'query_account'})
        account=wait_for('account_state',15)
        if account.get('group') not in (' ','+','%','@','*','&','~','#','§','☆','★'):
            raise ServiceBlocked('Showdown did not confirm an unrestricted account/connection; no challenge sent')
        session.setdefault('connection_checks',[]).append({'checked_at':time.time(),'server_group':account.get('group'),'unrestricted':True})
        if session.get('service_blocked'): session.setdefault('previous_service_blocks',[]).append(session.pop('service_blocked'))
        atomic_json(session_path,session)
        print('Local Node login verified; starting three serial curated-team games.',flush=True)
        while completed_games(session)<3 and len(session['attempts'])<settings['maximum_challenge_requests']:
            check_deadline()
            if session['attempts']:
                until=time.monotonic()+settings['cooldown_seconds']
                while time.monotonic()<until:
                    status('cooldown',remaining_seconds=round(until-time.monotonic()))
                    msg=receive()
                    if msg and msg['type']=='opponent_notice': print('Opponent notice:',msg['message'],flush=True)
            while monitor.reason:
                status('paused_resource',reason=monitor.reason);check_deadline();time.sleep(1)
            entry={'attempt':len(session['attempts'])+1,'requested_at':time.time(),'result':'pending','team_id':team['id'],
                'policy_seed':settings['seed']+len(session['attempts'])+1}
            session['attempts'].append(entry);atomic_json(session_path,session)
            bridge.send({'type':'challenge','team':team['packed']})
            print(f"Challenge request {entry['attempt']}; completed games {completed_games(session)}/3.",flush=True)
            status('waiting_for_acceptance')
            deadline=time.monotonic()+settings['challenge_timeout_seconds']
            hidden=torch.zeros(1,model.hidden,device='cuda')
            torch.manual_seed(entry['policy_seed'])
            requests=0;unavailable=0;latencies=[];turn=0;started=False
            while True:
                if time.monotonic()-last_status>=2: status('playing' if started else 'waiting_for_acceptance',room=active_room,requests=requests,turn=turn)
                if not started and time.monotonic()>deadline:
                    bridge.send({'type':'cancel'});entry.update(result='unaccepted_or_busy',ended_at=time.time());break
                msg=receive()
                if msg is None: continue
                kind=msg['type']
                if kind in ('notice','opponent_notice'):
                    entry.setdefault('notices',[]).append(msg['message']);atomic_json(session_path,session)
                    print('Showdown notice:',msg['message'],flush=True)
                elif kind=='battle_started':
                    started=True;active_room=msg['room'];entry.update(room=active_room,players=msg['players'],started_at=time.time())
                    atomic_json(session_path,session);status('playing',room=active_room)
                    print('Battle started:',active_room,flush=True)
                elif kind=='battle_event':
                    with (out/f"{msg['room']}.log").open('a',encoding='utf-8') as f:f.write(msg['line']+'\n')
                elif kind=='choice_unavailable': unavailable+=1
                elif kind=='request':
                    if not started or msg['room']!=active_room: raise RuntimeError('Unexpected live request')
                    if monitor.reason: raise RuntimeError('Resource guard reached during timed battle: '+monitor.reason)
                    if len(msg['observation'])!=cfg['model']['observation_dim'] or any(len(a)!=cfg['model']['action_dim'] for a in msg['actions']):
                        raise RuntimeError('Live feature dimensions differ from the trained encoder')
                    requests+=1;turn=max(turn,msg['turn'])
                    if requests>cfg['max_requests_per_game']: raise RuntimeError('Live game request ceiling exceeded')
                    began_inference=time.monotonic()
                    with torch.inference_mode():
                        obs,actions,mask,classes=packed3(torch,[msg],'cuda')
                        if not torch.isfinite(obs).all() or not torch.isfinite(actions).all(): raise RuntimeError('Nonfinite live features')
                        dist,_,hidden=model.forward_batch(obs,actions,hidden,mask,classes);choice=int(dist.sample().item())
                        probability=float(dist.probs[0,choice].item())
                    duty.finish(began_inference);latencies.append(time.monotonic()-began_inference)
                    bridge.send({'type':'choose','room':active_room,'id':msg['id'],'index':choice})
                    with (out/f'{active_room}-decisions.jsonl').open('a',encoding='utf-8') as f:
                        f.write(json.dumps({'turn':msg['turn'],'phase':msg['phase'],'choice':msg['choices'][choice],
                            'policy_probability':probability,'inference_seconds':latencies[-1],'baseline_audit':msg['baseline'][choice]})+'\n')
                elif kind=='end':
                    if msg['room']!=active_room: raise RuntimeError('Unexpected live result room')
                    winner=msg['winner'];result='draw' if winner is None else 'win' if winner.lower()==args.username.lower() else 'loss'
                    entry.update(result=result,winner=winner,requests=requests,turns=turn,unavailable_choices=unavailable,
                        max_inference_seconds=max(latencies,default=0),ended_at=time.time())
                    active_room=None;print(f'Game {completed_games(session)}/3: {result}',flush=True);break
            atomic_json(session_path,session);report()
        unchanged=digest(checkpoint)==fingerprint['checkpoint'] and Evaluator.model_digest(model)==parameter_digest and digest(train/'corpus.json')==corpus_fingerprint
        if not unchanged: raise RuntimeError('Frozen policy changed during live evaluation')
        atomic_json(out/'integrity.json',{'file_weights_unchanged':True,'in_memory_weights_unchanged':True,'checked_at':time.time()})
        report();status('complete' if completed_games(session)==3 else 'incomplete_opponent_unavailable',report=str(out/'report.md'))
    except BaseException as exc:
        if active_room:
            try: bridge.send({'type':'forfeit'})
            except Exception: pass
            session['attempts'][-1].update(result='aborted_infrastructure',error=str(exc))
        elif session['attempts'] and session['attempts'][-1]['result']=='pending':
            session['attempts'][-1].update(result='blocked_by_service' if isinstance(exc,ServiceBlocked) else 'not_started_infrastructure',error=str(exc))
        if isinstance(exc,ServiceBlocked): session['service_blocked']={'reason':str(exc),'observed_at':time.time()}
        atomic_json(session_path,session);report();status('blocked_external' if isinstance(exc,ServiceBlocked) else 'failed',reason=str(exc));raise
    finally:
        bridge.close();monitor.close()
        for lock in locks:lock.close()
        job.close()


if __name__=='__main__':
    code=0
    try:main()
    except BaseException:traceback.print_exc();code=1
    sys.stdout.flush();sys.stderr.flush()
    if 'torch' in sys.modules and sys.modules['torch'].cuda.is_initialized():os._exit(code)
    sys.exit(code)
