"""Keep the local comparison alive across its scheduled manual-resume pause."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import psutil

from .compare5 import ROOT,control,apply_scheduled_pause,digest,read_json
from .stage5_supervisor import Heartbeat,_terminate_owned
from .storage import atomic_json,latest_status


def run(config_path):
    cfg=json.loads((ROOT/config_path).read_text());out=(ROOT/cfg['run_directory']).resolve();out.relative_to(ROOT/'artifacts')
    for name,value in cfg['source_sha256'].items():
        if digest(ROOT/name)!=value:raise RuntimeError('Implementation fingerprint mismatch: '+name)
    import msvcrt
    lock=(out/'supervisor.lock').open('a+b');lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    keep_awake=ctypes.windll.kernel32.SetThreadExecutionState
    process=None;attempts=[]
    def status(state,**extra):
        atomic_json(out/'supervisor.json',{'state':state,'pid':os.getpid(),'updated_at_unix':time.time(),
            'scheduled_pause_at_unix':cfg['pause_at_unix'],'attempts':attempts,**extra})
    try:
        if not keep_awake(0x80000000|0x00000001):raise RuntimeError('Could not keep comparison awake')
        # Preserve control.json, especially a scheduled pause across a crash/restart.
        if not (out/'control.json').exists():atomic_json(out/'control.json',{'action':'run','origin':'first_start','requested_at':time.time()})
        for attempt in range(cfg.get('maximum_restarts',12)+1):
            apply_scheduled_pause(out,cfg['pause_at_unix'],time.time())
            if control(out).get('action')=='stop':status('stopped');return
            with (out/'console.log').open('a',encoding='utf-8') as log,(out/'error.log').open('a',encoding='utf-8') as err:
                error_offset=err.tell();started=time.time()
                process=subprocess.Popen([sys.executable,'-u','-m','vgc_pipeline.compare5','run','--config',config_path],cwd=ROOT,
                    stdout=log,stderr=err,creationflags=subprocess.CREATE_NO_WINDOW)
                item={'attempt':attempt+1,'pid':process.pid,'started_at':started};attempts.append(item)
                heartbeat=Heartbeat(time.monotonic(),started);pause_requested=None
                last_owned_state='initializing'
                while process.poll() is None:
                    apply_scheduled_pause(out,cfg['pause_at_unix'],time.time())
                    current=control(out);state=latest_status(out/'status.json')
                    try:owned={process.pid}|{p.pid for p in psutil.Process(process.pid).children(recursive=True)}
                    except psutil.NoSuchProcess:owned={process.pid}
                    previous_stamp=heartbeat.last_stamp
                    heartbeat.observe(state,owned,time.monotonic())
                    # A temporary status read failure cannot erase a pause acknowledgment.
                    if heartbeat.last_stamp>previous_stamp:
                        last_owned_state=state.get('state')
                    paused=current.get('action')=='pause'
                    if paused and pause_requested is None:pause_requested=time.monotonic()
                    if not paused:pause_requested=None
                    missing_pause=paused and last_owned_state!='paused' and time.monotonic()-pause_requested>45
                    stale=heartbeat.age(time.monotonic())>120
                    if current.get('action')=='stop':
                        item['stop_reason']='manual stop'
                        try:process.wait(timeout=40)
                        except subprocess.TimeoutExpired:_terminate_owned(process)
                    elif stale or missing_pause:
                        item['stop_reason']='unresponsive pause' if missing_pause else 'stale heartbeat'
                        # Preserve the human/scheduled control while recovering the child.
                        _terminate_owned(process)
                    else:
                        status('paused' if paused and last_owned_state=='paused' else 'running',
                            child_heartbeat_age_seconds=round(heartbeat.age(time.monotonic()),1))
                        time.sleep(2)
                item.update(exit_code=process.returncode,ended_at=time.time());process=None
            if control(out).get('action')=='stop':status('stopped');return
            if item['exit_code']==0:
                status('stopped',reason='Comparison worker exited; saved results can be resumed');return
            with (out/'error.log').open(encoding='utf-8',errors='replace') as errors:
                errors.seek(error_offset);reason=errors.read(16000).lower()
            if 'fingerprint mismatch' in reason or 'manifest mismatch' in reason:
                status('failed',reason='Deterministic compatibility check failed; see error.log');return
            if attempt>=cfg.get('maximum_restarts',12):status('failed',reason='Recovery allowance exhausted');return
            until=time.time()+min(600,10*2**attempt)
            while time.time()<until:
                apply_scheduled_pause(out,cfg['pause_at_unix'],time.time())
                if control(out).get('action')=='stop':status('stopped');return
                status('recovering',reason='Restarting from the durable completed-game ledger')
                time.sleep(min(2,max(0,until-time.time())))
    except BaseException as exc:
        status('failed',reason=str(exc));raise
    finally:
        if process is not None and process.poll() is None:_terminate_owned(process)
        keep_awake(0x80000000);lock.close()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--config',default='configs/compare5-20261104.json');args=p.parse_args();run(args.config)
