"""Finite local supervisor: preserve deadline, bounded crash recovery, stale-heartbeat detection."""
import argparse
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import psutil

from .storage import atomic_json,latest_status

ROOT=Path(__file__).resolve().parents[1]


def run(config_path):
    cfg=json.loads((ROOT/config_path).read_text());out=ROOT/cfg['run_directory'];out.mkdir(parents=True,exist_ok=True)
    import msvcrt
    lock=(out/'supervisor.lock').open('a+b');lock.seek(0)
    msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    deadline=time.time()+cfg['maximum_session_seconds'];attempts=[]
    atomic_json(out/'control.json',{'action':'run','requested_at':time.time()})
    def status(state,**extra):
        atomic_json(out/'supervisor.json',{'state':state,'pid':os.getpid(),'updated_at_unix':time.time(),
            'deadline_unix':deadline,'attempts':attempts,**extra})
    try:
        for attempt in range(3):
            if time.time()>=deadline:break
            action=json.loads((out/'control.json').read_text()).get('action')
            if action=='stop':status('stopped');return
            with (out/'console.log').open('a',encoding='utf-8') as log,(out/'error.log').open('a',encoding='utf-8') as err:
                started=time.time()
                process=subprocess.Popen([sys.executable,'-u','-m','vgc_pipeline.stage4','run','--config',config_path,'--deadline',str(deadline)],
                    cwd=ROOT,stdout=log,stderr=err,creationflags=subprocess.CREATE_NO_WINDOW)
                entry={'attempt':attempt+1,'pid':process.pid,'started_at':started};attempts.append(entry);status('running')
                try:
                    while process.poll() is None:
                        state=latest_status(out/'status.json')
                        # A previous process's status does not count as a heartbeat.
                        try:owned={process.pid}|{p.pid for p in psutil.Process(process.pid).children(recursive=True)}
                        except psutil.NoSuchProcess:owned={process.pid}
                        heartbeat=state.get('updated_at_unix',started) if state.get('pid') in owned else started
                        expired=time.time()>=deadline
                        stale=time.time()-heartbeat>120
                        action=json.loads((out/'control.json').read_text()).get('action')
                        if expired or stale or action=='stop':
                            atomic_json(out/'control.json',{'action':'stop','requested_at':time.time()})
                            entry['stop_reason']='deadline' if expired else 'stale heartbeat' if stale else 'user stop'
                            try:process.wait(timeout=40)
                            except subprocess.TimeoutExpired:
                                for child in reversed(psutil.Process(process.pid).children(recursive=True)):
                                    try:child.terminate()
                                    except psutil.NoSuchProcess:pass
                                process.terminate();process.wait(timeout=10)
                        else:
                            status('running',child_heartbeat_age_seconds=round(time.time()-heartbeat,1))
                            time.sleep(2)
                finally:
                    if process.poll() is None:process.terminate();process.wait(timeout=10)
                entry.update(exit_code=process.returncode,ended_at=time.time())
            state=latest_status(out/'status.json')
            if process.returncode==0 or entry.get('stop_reason') in ('deadline','user stop'):
                status('complete' if state.get('state') in ('stage_complete','pilot_complete','window_complete') else 'stopped');return
            # Implementation/config mismatch is deterministic; do not repeat it.
            if 'mismatch' in str(state.get('reason','')) or 'implementation changed' in str(state.get('reason','')):
                status('failed',reason=state.get('reason'));return
            if time.time()+10>=deadline:break
            atomic_json(out/'control.json',{'action':'run','requested_at':time.time()})
            status('recovering',reason='Child exited or stopped responding; resuming the last completed optimizer checkpoint')
            time.sleep(5)
        status('failed',reason='Bounded recovery allowance or session deadline reached')
    finally:
        lock.close()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--config',default='configs/stage4.json');a=p.parse_args();run(a.config)
