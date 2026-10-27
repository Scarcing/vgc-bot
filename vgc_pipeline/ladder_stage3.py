"""Bounded, serial rated M-C evaluation using a frozen stage-three checkpoint."""
import argparse
import json
import os
from pathlib import Path
import queue
import sys
import time
import traceback

from .bridge import Bridge
from .credential_store import read as read_password
from .evaluate import digest
from .live import ServiceBlocked
from .model3 import Policy3
from .storage import atomic_json

ROOT=Path(__file__).resolve().parents[1]


def run(checkpoint,out,games):
    import torch
    from .resources import ResourceMonitor,DutyCycle
    from .evaluate_stage2 import Evaluator
    if not 1<=games<=3:raise ValueError('A small evaluation batch is at most three rated games')
    saved=torch.load(checkpoint,map_location='cpu',weights_only=False);cfg=saved['config'];settings=cfg['ladder_evaluation']
    if saved['encoding']!='cts-v3-public-momentum1152-joint384-class-gated-gru256':raise RuntimeError('Wrong ladder checkpoint encoder')
    if not settings['enabled'] or settings['username']!='babayagarte':raise RuntimeError('Missing account authorization')
    out.mkdir(parents=True,exist_ok=True)
    if (out/'session.json').exists():raise RuntimeError('This reserved ladder batch already exists; do not repeat games')
    team=json.loads((ROOT/settings['team_path']).read_text());fingerprint=digest(checkpoint)
    torch.set_num_threads(cfg['resources']['torch_threads']);torch.set_num_interop_threads(1)
    torch.cuda.set_per_process_memory_fraction(cfg['resources']['torch_vram_gib']*1024**3/torch.cuda.get_device_properties(0).total_memory)
    model=Policy3(cfg['model']).cuda().eval();model.load_state_dict(saved['policy']);model.requires_grad_(False)
    parameters=Evaluator.model_digest(model);monitor=ResourceMonitor(cfg['resources'],ROOT);monitor.start()
    duty=DutyCycle(cfg['resources']['gpu_work_duty_fraction'])
    # The parent trainer's aggregate Job Object bounds this child and its Node transport.
    password=read_password();env={**os.environ,'SHOWDOWN_PASSWORD':password}
    bridge=Bridge(cfg['node'],ROOT,out/'transport.log',script='tools/ladder_stage3.cjs',env=env)
    del password;env.pop('SHOWDOWN_PASSWORD',None)
    session={'username':'babayagarte','format':'gen9championsvgc2026regmc','rated':True,'maximum_games':games,
        'checkpoint_sha256':fingerprint,'checkpoint_decisions':saved['decisions'],'team_id':team['id'],'games':[]}
    atomic_json(out/'session.json',session)
    (out/'team.txt').write_text(team['export']+'\n',encoding='utf-8')
    active=None;began=time.monotonic();last_status=0;last_message=None
    def status(state,**extra):
        nonlocal last_status
        last_status=time.monotonic()
        atomic_json(out/'status.json',{'state':state,'pid':os.getpid(),'updated_at_unix':time.time(),
            'completed_games':sum(g.get('result') in ['win','loss','draw'] for g in session['games']),
            'target_games':games,'resources':monitor.latest,**extra})
    def report():
        lines=['# Frozen rated-ladder evaluation','',f"Checkpoint decisions: {saved['decisions']:,}. Team: {team['title']}. No optimizer or live learning.",
            '','| Game | Opponent | Result | Room | Turns |','| --- | --- | --- | --- | --- |']
        for i,g in enumerate(session['games'],1):
            room=g.get('room','');link=f'[{room}](https://play.pokemonshowdown.com/{room})' if room else '—'
            lines.append(f"| {i} | {g.get('opponent','—')} | {g['result']} | {link} | {g.get('turns','—')} |")
        lines+=['','Small rated batches are evaluation samples; no external opponent is assumed to be human. Search failures and infrastructure aborts are separate from competitive losses.']
        (out/'report.md').write_text('\n'.join(lines)+'\n',encoding='utf-8')
    def receive():
        nonlocal last_message
        try:
            if json.loads((out/'control.json').read_text()).get('action')=='stop':raise InterruptedError('Ladder evaluation stopped by parent')
        except FileNotFoundError:pass
        if time.monotonic()-began>settings['session_limit_seconds']:raise TimeoutError('Ladder batch deadline')
        if time.time()>=cfg['window_end_unix']:raise InterruptedError('Authorized training/evaluation window ended')
        try:msg=bridge.messages.get(timeout=1)
        except queue.Empty:return None
        last_message=msg
        if msg['type']=='rating_update':
            entry=next((g for g in session['games'] if g.get('room')==msg['room']),None)
            if entry is not None:
                entry.setdefault('rating_updates',[]).append(msg['message']);atomic_json(out/'session.json',session)
            return None
        if msg['type']=='service_blocked':raise ServiceBlocked(msg['message'])
        if msg['type'] in ['fatal','eof','disconnected','battle_error']:raise RuntimeError(msg.get('message',msg['type']))
        return msg
    def wait(kind,seconds):
        deadline=time.monotonic()+seconds
        while time.monotonic()<deadline:
            msg=receive()
            if msg and msg['type']==kind:return msg
        raise TimeoutError('Showdown did not confirm '+kind)
    try:
        status('connecting');bridge.send({'type':'connect','username':'babayagarte','mode':'rated-ladder','encoding':'structured-v3','challengeLimit':games})
        wait('logged_in',40);bridge.send({'type':'query_account'});account=wait('account_state',15)
        if account.get('group') not in [' ','+','%','@','*','&','~','#','§','☆','★']:
            raise ServiceBlocked('Account/connection restriction; no rated search sent')
        session['connection_check']={'group':account['group'],'unrestricted':True,'checked_at':time.time()};atomic_json(out/'session.json',session)
        for number in range(games):
            while monitor.reason:status('paused_resource',reason=monitor.reason);receive()
            if number:
                until=time.monotonic()+30
                while time.monotonic()<until:status('cooldown');receive()
            entry={'number':number+1,'result':'pending','requested_at':time.time()};session['games'].append(entry);atomic_json(out/'session.json',session)
            bridge.send({'type':'search','team':team['packed']});status('searching')
            deadline=time.monotonic()+300;started=False;hidden=torch.zeros(1,model.hidden,device='cuda');requests=0;turn=0
            torch.manual_seed(cfg['seed']+saved['decisions']+number)
            while True:
                if time.monotonic()-last_status>2:status('playing' if started else 'searching',room=active,requests=requests,turn=turn)
                if not started and time.monotonic()>deadline:
                    bridge.send({'type':'cancel'});entry.update(result='search_timeout',ended_at=time.time());break
                msg=receive()
                if not msg:continue
                if msg['type']=='battle_started':
                    active=msg['room'];started=True;opponents=[name for name in msg['players'].values() if name.lower()!='babayagarte']
                    entry.update(room=active,opponent=opponents[0] if opponents else 'unknown',started_at=time.time());atomic_json(out/'session.json',session)
                elif msg['type']=='battle_event':
                    with (out/(msg['room']+'.log')).open('a',encoding='utf-8') as f:f.write(msg['line']+'\n')
                elif msg['type']=='choice_unavailable':entry['unavailable_choices']=entry.get('unavailable_choices',0)+1
                elif msg['type']=='request':
                    if not started or msg['room']!=active:raise RuntimeError('Unexpected rated battle request')
                    if monitor.reason:raise RuntimeError('Resource guard reached during timed ladder battle: '+monitor.reason)
                    requests+=1;turn=max(turn,msg['turn'])
                    if requests>cfg['max_requests_per_game']:raise RuntimeError('Live request ceiling')
                    from .stage3 import packed3
                    began_inference=time.monotonic()
                    with torch.inference_mode():
                        obs,actions,mask,classes=packed3(torch,[msg],'cuda');dist,_,hidden=model.forward_batch(obs,actions,hidden,mask,classes);index=int(dist.sample().item())
                    duty.finish(began_inference)
                    bridge.send({'type':'choose','room':active,'id':msg['id'],'index':index})
                    with (out/(active+'-decisions.jsonl')).open('a',encoding='utf-8') as f:f.write(json.dumps({'turn':msg['turn'],'phase':msg['phase'],'choice':msg['choices'][index],
                        'inference_seconds':time.monotonic()-began_inference,'tactical':msg['tactical'][index]})+'\n')
                elif msg['type']=='end':
                    if msg['room']!=active:raise RuntimeError('Unexpected result room')
                    winner=msg['winner'];result='draw' if winner is None else 'win' if winner.lower()=='babayagarte' else 'loss'
                    entry.update(result=result,winner=winner,turns=turn,requests=requests,ended_at=time.time());active=None;break
            atomic_json(out/'session.json',session);report()
            until=time.monotonic()+5
            while time.monotonic()<until:receive()
        if digest(checkpoint)!=fingerprint or Evaluator.model_digest(model)!=parameters:raise RuntimeError('Frozen evaluation policy changed')
        atomic_json(out/'integrity.json',{'file_weights_unchanged':True,'in_memory_weights_unchanged':True,'checked_at':time.time()})
        report();status('complete',report=str(out/'report.md'))
    except BaseException as exc:
        if active:
            try:bridge.send({'type':'forfeit'})
            except Exception:pass
        if session['games'] and session['games'][-1]['result']=='pending':session['games'][-1].update(result='aborted_infrastructure',error=str(exc),ended_at=time.time())
        atomic_json(out/'session.json',session);report();status('blocked_external' if isinstance(exc,ServiceBlocked) else 'failed',reason=str(exc));raise
    finally:bridge.close();monitor.close()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--checkpoint',type=Path,required=True);p.add_argument('--out',type=Path,required=True);p.add_argument('--games',type=int,default=3);a=p.parse_args()
    code=0
    try:run(a.checkpoint,a.out,a.games)
    except BaseException:traceback.print_exc();code=1
    sys.stdout.flush();sys.stderr.flush()
    if 'torch' in sys.modules and sys.modules['torch'].cuda.is_initialized():os._exit(code)
    sys.exit(code)
