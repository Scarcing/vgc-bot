"""Own the local trainer outside Codex; recover crashes within the authorized window."""
import argparse
import ctypes
import json
import os
from pathlib import Path
import subprocess
import sys
import time
import psutil
from .storage import atomic_json,latest_status
from .stage5_supervisor import Heartbeat,_terminate_owned

ROOT=Path(__file__).resolve().parents[1]


def run(config_path):
    cfg=json.loads((ROOT/config_path).read_text());out=(ROOT/cfg['run_directory']).resolve()
    out.relative_to(ROOT/'artifacts');out.mkdir(exist_ok=True,parents=True)
    import msvcrt
    lock=(out/'supervisor.lock').open('a+b');lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    process=None;attempts=[];keep_awake=ctypes.windll.kernel32.SetThreadExecutionState
    def read(path,default):
        try:return json.loads(path.read_text(encoding='utf-8'))
        except (OSError,ValueError):return default
    def control():return read(out/'control.json',{'action':'pause'})
    def window():return read(out/'window.json',{'pause_at_unix':0})
    def publish(state,**extra):
        atomic_json(out/'supervisor.json',{'state':state,'pid':os.getpid(),'updated_at_unix':time.time(),
                    'pause_at_unix':window().get('pause_at_unix'),'attempts':attempts[-30:],**extra})
    try:
        keep_awake(0x80000000|0x00000001)
        failures=0
        while True:
            if time.time()>=window().get('pause_at_unix',0):
                atomic_json(out/'control.json',{'action':'pause','origin':'authorized_deadline','requested_at':time.time()})
                publish('paused_deadline',reason='Checkpoint retained; manual continuation requires a new authorized deadline');return
            if control().get('action')=='stop':publish('stopped');return
            if control().get('action')!='run':
                publish('paused',reason='Waiting for manual resume');time.sleep(2);continue
            started=time.time()
            with (out/'console.log').open('a',encoding='utf-8') as log,(out/'error.log').open('a',encoding='utf-8') as err:
                process=subprocess.Popen([sys.executable,'-u','-m','vgc_pipeline.md_v1_worldcup','run','--config',config_path],
                    cwd=ROOT,stdout=log,stderr=err,creationflags=subprocess.CREATE_NO_WINDOW)
                entry={'pid':process.pid,'started_at':started};attempts.append(entry)
                heartbeat=Heartbeat(time.monotonic(),started)
                while process.poll() is None:
                    current=latest_status(out/'status.json')
                    try:owned={process.pid}|{p.pid for p in psutil.Process(process.pid).children(recursive=True)}
                    except psutil.NoSuchProcess:owned={process.pid}
                    heartbeat.observe(current,owned,time.monotonic())
                    age=heartbeat.age(time.monotonic())
                    if age>180:
                        atomic_json(out/'control.json',{'action':'stop','origin':'watchdog','requested_at':time.time()})
                        try:process.wait(timeout=40)
                        except subprocess.TimeoutExpired:_terminate_owned(process)
                        entry['watchdog']=True
                    else:
                        publish(current.get('state','starting'),child_pid=process.pid,heartbeat_age_seconds=round(age,1))
                        # Trainer checks deadline at each computation boundary.
                        if time.time()>window().get('pause_at_unix',0)+60:
                            _terminate_owned(process);entry['deadline_force_cleanup']=True
                        else:time.sleep(2)
                entry.update(ended_at=time.time(),exit_code=process.returncode);process=None
            state=latest_status(out/'status.json')
            if time.time()>=window().get('pause_at_unix',0):
                atomic_json(out/'control.json',{'action':'pause','origin':'authorized_deadline','requested_at':time.time()})
                publish('paused_deadline',reason='Training window paused; policy/optimizer checkpoints retained');return
            current=control()
            if current.get('action')=='stop' and current.get('origin')!='watchdog':publish('stopped');return
            if entry['exit_code']==0 and state.get('state') in ('pilot_complete','paused_budget'):publish(state['state']);return
            reason=str(state.get('reason',''))
            if any(s in reason.lower() for s in ('mismatch','fingerprint','implementation changed','source checkpoint changed','corpus changed')):
                publish('failed',reason='Compatibility error; see error.log');return
            failures=0 if time.time()-started>600 else failures+1
            if failures>12:publish('failed',reason='Repeated startup failures; inspect error.log');return
            if current.get('origin')=='watchdog':atomic_json(out/'control.json',{'action':'run','origin':'watchdog_recovery','requested_at':time.time()})
            until=min(window().get('pause_at_unix',0),time.time()+min(60,5*2**min(failures,4)))
            while time.time()<until:
                if control().get('action')=='stop':publish('stopped');return
                publish('recovering',reason='Restoring the last optimizer checkpoint');time.sleep(2)
    finally:
        if process and process.poll() is None:
            atomic_json(out/'control.json',{'action':'stop','origin':'supervisor_cleanup','requested_at':time.time()})
            try:process.wait(timeout=40)
            except subprocess.TimeoutExpired:_terminate_owned(process)
        keep_awake(0x80000000);lock.close()


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__);parser.add_argument('--config',default='configs/md-v1-cts-worldcup-20261209.json')
    run(parser.parse_args().config)
