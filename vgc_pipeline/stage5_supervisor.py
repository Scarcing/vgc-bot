"""Local stage-five training under an absolute authorized deadline, including crash recovery."""
import argparse
import ctypes
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
import time

import psutil
from .storage import atomic_json,latest_status

ROOT=Path(__file__).resolve().parents[1]
TERMINAL={'stage_complete','pilot_complete','window_complete'}


def deadline_for(cfg,now):
    deadline=float(cfg['window_end_unix'])
    if deadline>now+cfg['maximum_session_seconds']+1:
        raise ValueError('Session cap would truncate the configured absolute training window')
    return deadline


def control(out):
    try:return json.loads((out/'control.json').read_text())
    except (OSError,ValueError):return {'action':'pause','reason':'Control file unavailable'}


def verify_controller(cfg):
    expected=cfg['window_controller_sha256']
    if hashlib.sha256(Path(__file__).read_bytes()).hexdigest()!=expected:
        raise RuntimeError('Window supervisor implementation changed; prepare an explicit new-run migration')


def _terminate_owned(process):
    if process.poll() is not None:return
    try:children=psutil.Process(process.pid).children(recursive=True)
    except psutil.NoSuchProcess:children=[]
    for child in reversed(children):
        try:child.terminate()
        except psutil.NoSuchProcess:pass
    try:process.terminate();process.wait(timeout=10)
    except ProcessLookupError:pass


class Heartbeat:
    """Retain the last good heartbeat across transient status-file read failures."""
    def __init__(self,monotonic_now,started):
        self.last_good=monotonic_now;self.started=started;self.last_stamp=started-1
    def observe(self,state,owned,monotonic_now):
        stamp=state.get('updated_at_unix',0)
        if state.get('pid') in owned and stamp>=self.started and stamp>self.last_stamp:
            self.last_good=monotonic_now;self.last_stamp=stamp
    def age(self,monotonic_now):return monotonic_now-self.last_good


def run(config_path):
    cfg=json.loads((ROOT/config_path).read_text());verify_controller(cfg)
    out=(ROOT/cfg['run_directory']).resolve();out.relative_to(ROOT/'artifacts');out.mkdir(parents=True,exist_ok=True)
    deadline=deadline_for(cfg,time.time());attempts=[];process=None
    def status(state,**extra):
        payload={'state':state,'pid':os.getpid(),'updated_at_unix':time.time(),'deadline_unix':deadline,
                 'hours_remaining':round(max(0,deadline-time.time())/3600,2),'attempts':attempts,**extra}
        try:atomic_json(out/'supervisor.json',payload,timeout=.5)
        except OSError:
            try:atomic_json(out/'window-supervisor-fallback.json',payload,timeout=.5)
            except OSError:pass
    import msvcrt
    lock=(out/'supervisor.lock').open('a+b');lock.seek(0);msvcrt.locking(lock.fileno(),msvcrt.LK_NBLCK,1)
    keep_awake=ctypes.windll.kernel32.SetThreadExecutionState
    try:
        if time.time()>=deadline:status('window_complete',reason='Authorized deadline has passed');return
        if not keep_awake(0x80000000|0x00000001):raise RuntimeError('Could not inhibit automatic system sleep')
        maximum_restarts=int(cfg.get('maximum_restarts',8))
        if not 0<=maximum_restarts<=12:raise ValueError('Recovery limit must be 0–12')
        atomic_json(out/'control.json',{'action':'run','requested_at':time.time(),'origin':'explicit_start'})
        for attempt in range(maximum_restarts+1):
            if time.time()>=deadline:status('window_complete');return
            if control(out).get('action')=='stop':status('stopped',reason='User stop');return
            verify_controller(cfg)
            with (out/'console.log').open('a',encoding='utf-8') as log,(out/'error.log').open('a',encoding='utf-8') as err:
                error_offset=err.tell();started=time.time()
                process=subprocess.Popen([sys.executable,'-u','-m','vgc_pipeline.stage5','run','--config',config_path,'--deadline',str(deadline)],
                    cwd=ROOT,stdout=log,stderr=err,creationflags=subprocess.CREATE_NO_WINDOW)
                heartbeat=Heartbeat(time.monotonic(),started)
                entry={'attempt':attempt+1,'pid':process.pid,'started_at':started};attempts.append(entry);status('running')
                while process.poll() is None:
                    state=latest_status(out/'status.json')
                    try:owned={process.pid}|{p.pid for p in psutil.Process(process.pid).children(recursive=True)}
                    except psutil.NoSuchProcess:owned={process.pid}
                    heartbeat.observe(state,owned,time.monotonic())
                    current=control(out);expired=time.time()>=deadline;stale=heartbeat.age(time.monotonic())>120
                    if expired or current.get('action')=='stop' or stale:
                        if expired:
                            entry['stop_reason']='deadline';origin='window_deadline'
                        elif current.get('action')=='stop':
                            entry['stop_reason']='user stop';origin=current.get('origin','user')
                        else:
                            entry['stop_reason']='stale heartbeat';entry['prior_action']=current.get('action','run');origin='window_watchdog'
                        if expired or stale:atomic_json(out/'control.json',{'action':'stop','requested_at':time.time(),'origin':origin})
                        try:process.wait(timeout=40)
                        except subprocess.TimeoutExpired:_terminate_owned(process)
                    else:
                        status('paused' if current.get('action')=='pause' else 'running',child_heartbeat_age_seconds=round(heartbeat.age(time.monotonic()),1))
                        time.sleep(2)
                entry.update(exit_code=process.returncode,ended_at=time.time());process=None
            state=latest_status(out/'status.json');current=control(out)
            if time.time()>=deadline or entry.get('stop_reason')=='deadline' or state.get('state')=='window_complete':
                status('window_complete');return
            if current.get('action')=='stop' and current.get('origin')!='window_watchdog':
                status('stopped',reason='User stop');return
            if entry['exit_code']==0 and state.get('state') in TERMINAL:
                status('complete',reason=state.get('reason'));return
            if entry.get('stop_reason')=='user stop':status('stopped');return
            with (out/'error.log').open(encoding='utf-8',errors='replace') as errors:
                errors.seek(error_offset);error_text=errors.read(12000)
            reason=str(state.get('reason',''))+' '+error_text
            if any(s in reason.lower() for s in ('implementation changed','checkpoint/config/encoding mismatch','corpus changed','source checkpoint changed','fingerprint','mismatch')):
                status('failed',reason='Deterministic compatibility failure; see error.log');return
            if attempt>=maximum_restarts:status('failed',reason='Bounded crash-recovery allowance exhausted');return
            # A watchdog stop belongs to the controller. Respect newer human controls.
            if current.get('origin')=='window_watchdog':
                atomic_json(out/'control.json',{'action':entry.get('prior_action','run'),'requested_at':time.time(),'origin':'watchdog_recovery'})
            backoff_until=min(deadline,time.time()+min(600,10*2**attempt))
            while time.time()<backoff_until:
                if control(out).get('action')=='stop':status('stopped',reason='User stop during recovery');return
                status('recovering',reason='Resuming the last completed optimizer checkpoint',backoff_seconds=round(backoff_until-time.time()))
                time.sleep(min(2,max(0,backoff_until-time.time())))
        status('failed',reason='Recovery loop ended unexpectedly')
    except BaseException as exc:
        status('failed',reason=str(exc));raise
    finally:
        if process is not None and process.poll() is None:
            atomic_json(out/'control.json',{'action':'stop','requested_at':time.time(),'origin':'supervisor_cleanup'})
            try:process.wait(timeout=40)
            except subprocess.TimeoutExpired:_terminate_owned(process)
        keep_awake(0x80000000);lock.close()


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--config',required=True);a=p.parse_args();run(a.config)
