"""Bounded scheduled frozen ladder evaluations inside the authorized local run."""
import json
from pathlib import Path
import subprocess
import sys
import time

from . import __main__ as base
from .storage import atomic_json


def run_due_batch(trainer):
    settings=trainer.config.get('ladder_evaluation',{})
    if not settings.get('enabled'):return
    ledger_path=base.RUN/'ladder-schedule.json'
    ledger=base.load_json(ledger_path,{'batches':[]})
    if ledger.get('blocked_external'):return
    elapsed=(time.time()-trainer.config['window_start_unix'])/3600
    due=[h for h in settings['at_window_hours'] if h<=elapsed and not any(b['window_hour']==h for b in ledger['batches'])]
    if not due or trainer.config['window_end_unix']-time.time()<settings['session_limit_seconds']+60:return
    reserved=sum(b.get('reserved_games',settings['games_per_batch']) for b in ledger['batches'])
    remaining=settings['maximum_total_games']-reserved
    if remaining<=0:return
    champion=base.RUN/'champion.pt'
    if not champion.exists():return
    hour=due[0];out=base.RUN/f'ladder-hour-{hour:02d}';out.mkdir(parents=True,exist_ok=True)
    frozen=out/'policy.pt';frozen.write_bytes(champion.read_bytes())
    batch_games=min(settings['games_per_batch'],remaining)
    entry={'window_hour':hour,'started_at':time.time(),'state':'starting','directory':str(out),'reserved_games':batch_games}
    ledger['batches'].append(entry);atomic_json(ledger_path,ledger)
    for w in trainer.workers:w.close()
    trainer.workers=[];trainer.torch.cuda.empty_cache()
    log=(out/'console.log').open('w',encoding='utf-8');err=(out/'error.log').open('w',encoding='utf-8')
    process=None
    try:
        command=[sys.executable,'-u','-m','vgc_pipeline.ladder_stage3','--checkpoint',str(frozen),'--out',str(out),'--games',str(batch_games)]
        process=subprocess.Popen(command,cwd=base.ROOT,stdout=log,stderr=err,creationflags=subprocess.CREATE_NO_WINDOW)
        while process.poll() is None:
            if base.read_control() in ('pause','stop') or time.time()>=trainer.config['window_end_unix']:
                atomic_json(out/'control.json',{'action':'stop'})
            trainer.status('rated_ladder_evaluation',f'Frozen batch at hour {hour}; local optimizer paused',force=True)
            time.sleep(2)
        state=base.load_json(out/'status.json',{})
        entry.update(state=state.get('state','failed'),ended_at=time.time(),exit_code=process.returncode)
        if state.get('state')=='blocked_external':ledger['blocked_external']=state.get('reason','Service restriction')
    except Exception as exc:
        entry.update(state='failed',error=str(exc),ended_at=time.time())
        # External evaluation failures must not discard a healthy local trainer.
        if process and process.poll() is None:process.terminate()
    finally:
        log.close();err.close();atomic_json(ledger_path,ledger);trainer.start_workers()
