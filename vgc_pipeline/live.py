"""Up to three sequential, frozen checkpoint challenges to mikumiku37 only."""
from __future__ import annotations

import argparse
import hashlib
import json
import os
from pathlib import Path
import queue
import random
import sys
import time

from .storage import atomic_json, latest_status

ROOT=Path(__file__).resolve().parents[1]
OUT=ROOT/'artifacts/live-mikumiku37'


class ServiceBlocked(RuntimeError):
    pass


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('command',choices=['run','status'],default='status',nargs='?')
    parser.add_argument('--username',default=os.environ.get('SHOWDOWN_USERNAME','babayagarte'))
    parser.add_argument('--password-stdin',action='store_true')
    parser.add_argument('--password-prompt',action='store_true')
    parser.add_argument('--recheck-connection',action='store_true',help='Recheck server restrictions after a user-reported network fix; does not change routing')
    args=parser.parse_args()
    if args.command=='status': print(json.dumps(latest_status(OUT/'status.json'),indent=2)); return
    prior_session=OUT/'session.json'
    if prior_session.exists():
        prior=json.loads(prior_session.read_text())
        if len(prior.get('attempts',[]))>=min(prior.get('maximum_challenges',3),3):
            print('This authorized three-challenge budget is already used. No connection will be made.')
            return
        if prior.get('service_blocked') and not args.recheck_connection:
            print('Live evaluation is blocked by Showdown. No retry will be made until the connection restriction is resolved and reviewed.')
            return
    if args.password_prompt:
        import getpass
        password=getpass.getpass('Showdown password (hidden): ')
    else:
        password=sys.stdin.readline().rstrip('\r\n') if args.password_stdin else os.environ.get('SHOWDOWN_PASSWORD')
    if not password: raise RuntimeError('Provide SHOWDOWN_PASSWORD or --password-stdin; credentials are never saved')
    from .resources import apply_limits,ResourceMonitor,DutyCycle
    from .bridge import Bridge
    from .model import Policy
    import torch
    import msvcrt
    OUT.mkdir(parents=True,exist_ok=True)
    cfg=json.loads((ROOT/'configs/pipeline.json').read_text())
    settings=json.loads((ROOT/'configs/evaluation.json').read_text())['live']
    lock=(ROOT/'artifacts/pipeline/run.lock').open('a+b'); lock.seek(0)
    msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    job=apply_limits(cfg['resources'])
    torch.set_num_threads(cfg['resources']['torch_threads'])
    torch.set_num_interop_threads(1)
    torch.cuda.set_per_process_memory_fraction(cfg['resources']['torch_vram_gib']*1024**3/torch.cuda.get_device_properties(0).total_memory)
    monitor=ResourceMonitor(cfg['resources'],ROOT); monitor.start()
    duty=DutyCycle(cfg['resources']['gpu_work_duty_fraction'])
    checkpoint=ROOT/'artifacts/pipeline'/json.loads((ROOT/'artifacts/pipeline/latest.json').read_text())['path']
    saved=torch.load(checkpoint,map_location='cuda',weights_only=False)
    model=Policy(cfg['model']).cuda().eval(); model.load_state_dict(saved['policy'])
    corpus_path=ROOT/'artifacts/pipeline/corpus.json'
    if hashlib.sha256(corpus_path.read_bytes()).hexdigest()!=saved['corpus_sha256']: raise RuntimeError('Corpus mismatch')
    corpus=json.loads(corpus_path.read_text())
    rng=random.Random(20261016)
    torch.manual_seed(20261016)
    session_path=OUT/'session.json'
    session=json.loads(session_path.read_text()) if session_path.exists() else {
        'opponent':'mikumiku37','format':settings['format'],'checkpoint':checkpoint.name,
        'checkpoint_sha256':hashlib.sha256(checkpoint.read_bytes()).hexdigest(),
        'maximum_challenges':3,'attempts':[],'concurrency':1,
        'team_provenance':'Three preselected legal starter-corpus teams; not expert tournament teams',
        'external_rating_inference':False}
    if session['checkpoint_sha256']!=hashlib.sha256(checkpoint.read_bytes()).hexdigest(): raise RuntimeError('Live session checkpoint changed')
    if len(session['attempts'])>=min(settings['maximum_challenges'],3):
        print('This authorized three-challenge budget is already used.'); return
    atomic_json(session_path,session)
    env={**os.environ,'SHOWDOWN_PASSWORD':password}
    bridge=Bridge(cfg['node'],ROOT,OUT/'transport.log',script='tools/live_bridge.cjs',env=env)
    del password; env.pop('SHOWDOWN_PASSWORD',None)
    began=time.monotonic(); active_room=None; logged_in=False

    def status(state,**extra):
        payload={'state':state,'pid':os.getpid(),'updated_at_unix':time.time(),'challenges_sent':len(session['attempts']),
                 'opponent':'mikumiku37','resources':monitor.latest,'effective_windows_limits':job.verified,**extra}
        try: atomic_json(OUT/'status.json',payload,timeout=.3)
        except OSError:
            try: atomic_json(OUT/'status-fallback.json',payload,timeout=.3)
            except OSError: pass

    def receive(timeout=1):
        try: return bridge.messages.get(timeout=timeout)
        except queue.Empty: return None

    def check(msg):
        if msg and msg['type']=='service_blocked': raise ServiceBlocked(msg['message'])
        if msg and msg['type'] in ('fatal','eof','disconnected','battle_error'):
            raise RuntimeError(msg.get('message',msg['type']))

    try:
        status('connecting')
        bridge.send({'type':'connect','username':args.username,'opponent':'mikumiku37'})
        deadline=time.monotonic()+40
        while time.monotonic()<deadline:
            msg=receive(); check(msg)
            if msg and msg['type']=='logged_in': logged_in=True; break
            if msg and msg['type']=='notice': print('Login notice:',msg['message'],flush=True)
        if not logged_in: raise TimeoutError('Showdown login not confirmed within 40 seconds')
        status('checking_connection_restrictions')
        bridge.send({'type':'query_account'})
        deadline=time.monotonic()+15
        verified_group=None
        while time.monotonic()<deadline:
            msg=receive(); check(msg)
            if msg and msg['type']=='account_state':
                verified_group=msg.get('group')
                break
        if verified_group not in (' ', '+', '%', '@', '*', '&', '~', '#', '§', '☆', '★'):
            raise ServiceBlocked('Showdown did not confirm an unrestricted account/connection. No challenge was sent.')
        session.setdefault('connection_checks',[]).append({'checked_at':time.time(),'server_group':verified_group,'unrestricted':True})
        if session.get('service_blocked'):
            session.setdefault('previous_service_blocks',[]).append(session.pop('service_blocked'))
        atomic_json(session_path,session)
        print('Logged in. Beginning bounded direct-challenge evaluation.',flush=True)
        for number in range(len(session['attempts']),min(settings['maximum_challenges'],3)):
            if time.monotonic()-began>settings['session_limit_seconds']: break
            while monitor.reason:
                status('paused_resource',reason=monitor.reason)
                if time.monotonic()-began>settings['session_limit_seconds']: raise TimeoutError('Resource wait exceeded session limit')
                time.sleep(1)
            if number>0:
                until=time.monotonic()+settings['cooldown_seconds']
                while time.monotonic()<until:
                    status('cooldown',remaining_seconds=round(until-time.monotonic()))
                    msg=receive(); check(msg)
            team_index=[0,5,10][number]%len(corpus['test'])
            entry={'attempt':number+1,'requested_at':time.time(),'team_index':team_index,'pool':'test','result':'pending'}
            session['attempts'].append(entry)
            # Reserve this attempt durably before sending so restarts cannot spam challenges.
            atomic_json(session_path,session)
            bridge.send({'type':'challenge','team':corpus['test'][team_index]['packed']})
            print(f'Challenge {number+1}/3 requested; waiting for acceptance.',flush=True)
            status('waiting_for_acceptance')
            deadline=time.monotonic()+settings['challenge_timeout_seconds']
            hidden=torch.zeros(1,model.hidden,device='cuda')
            started=False; requests=0; unavailable=0; latencies=[]
            while True:
                if time.monotonic()-getattr(main,'last_heartbeat',0)>2:
                    status('playing' if started else 'waiting_for_acceptance',room=active_room,requests=requests)
                    main.last_heartbeat=time.monotonic()
                if not started and time.monotonic()>deadline:
                    bridge.send({'type':'cancel'}); entry['result']='unaccepted_or_busy'; break
                if time.monotonic()-began>settings['session_limit_seconds']: raise TimeoutError('Live evaluation session time limit')
                msg=receive(); check(msg)
                if msg is None: continue
                if msg['type'] in ('notice','opponent_notice'):
                    entry.setdefault('notices',[]).append(msg['message'])
                    print('Showdown notice:',msg['message'],flush=True)
                    atomic_json(session_path,session)
                elif msg['type']=='battle_started':
                    started=True; active_room=msg['room']; entry.update(room=active_room,players=msg['players'],started_at=time.time())
                    atomic_json(session_path,session); status('playing',room=active_room)
                    print('Battle started:',active_room,flush=True)
                elif msg['type']=='battle_event':
                    with (OUT/f"{msg['room']}.log").open('a',encoding='utf-8') as f: f.write(msg['line']+'\n')
                elif msg['type']=='choice_unavailable': unavailable+=1
                elif msg['type']=='request':
                    if not started or msg['room']!=active_room: raise RuntimeError('Unexpected live decision')
                    if monitor.reason: raise RuntimeError('Resource reserve reached during battle; ending evaluation')
                    requests+=1
                    start=time.monotonic()
                    with torch.inference_mode():
                        dist,_,hidden=model(torch.tensor(msg['observation'],device='cuda').unsqueeze(0),torch.tensor(msg['actions'],device='cuda'),hidden)
                        choice=int(dist.sample().item())
                    duty.finish(start); latencies.append(time.monotonic()-start)
                    bridge.send({'type':'choose','room':active_room,'id':msg['id'],'index':choice})
                    with (OUT/f'{active_room}-decisions.jsonl').open('a',encoding='utf-8') as f:
                        f.write(json.dumps({'turn':msg['turn'],'phase':msg['phase'],'choice':msg['choices'][choice],'inference_seconds':latencies[-1]})+'\n')
                    status('playing',room=active_room,requests=requests)
                elif msg['type']=='end':
                    if msg['room']!=active_room: raise RuntimeError('Unexpected live result room')
                    winner=msg['winner']; entry['winner']=winner
                    entry['result']='draw' if winner is None else 'win' if winner.lower()==args.username.lower() else 'loss'
                    entry.update(requests=requests,unavailable_choices=unavailable,max_inference_seconds=max(latencies,default=0),ended_at=time.time())
                    active_room=None
                    print(f"Challenge {number+1}: {entry['result']}",flush=True)
                    break
            atomic_json(session_path,session)
        status('complete',session_path=str(session_path))
    except BaseException as exc:
        if active_room:
            try: bridge.send({'type':'forfeit'})
            except Exception: pass
            session['attempts'][-1].update(result='aborted_infrastructure',error=str(exc))
        elif session['attempts'] and session['attempts'][-1]['result']=='pending':
            session['attempts'][-1].update(result='blocked_by_service' if isinstance(exc,ServiceBlocked) else 'not_started_infrastructure',error=str(exc))
        if isinstance(exc,ServiceBlocked): session['service_blocked']={'reason':str(exc),'observed_at':time.time()}
        atomic_json(session_path,session)
        status('blocked_external' if isinstance(exc,ServiceBlocked) else 'failed',reason=str(exc))
        raise
    finally:
        bridge.close(); monitor.close(); lock.close()


if __name__=='__main__': main()
