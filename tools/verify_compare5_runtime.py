"""Short real-GPU test of scheduled pause, durable results and manual resumption."""
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from vgc_pipeline.compare5 import manual_control,digest
from vgc_pipeline.storage import atomic_json,latest_status


def main():
    cfg=json.loads((ROOT/'configs/compare5-20261104.json').read_text())
    suffix=sys.argv[1] if len(sys.argv)>1 else ''
    if suffix and (not suffix.isdigit()):raise ValueError('Verification suffix must be numeric')
    out=ROOT/('artifacts/compare5-runtime-verification'+suffix);profile=ROOT/('configs/compare5-runtime-verification'+suffix+'.json')
    if out.exists():raise RuntimeError('Preserve previous verification evidence')
    pause_after=25 if suffix else 45
    out.mkdir();cfg.update(run_directory=str(out.relative_to(ROOT)).replace('\\','/'),pause_at_unix=time.time()+pause_after,parallel_games=6)
    cfg['scheduled_pause_hkt']=f'Runtime test: {pause_after} seconds after setup'
    atomic_json(profile,cfg);atomic_json(out/'control.json',{'action':'run','origin':'verification'})
    began=time.monotonic();last=None
    def wait(predicate):
        nonlocal last
        while time.monotonic()-began<160:
            s=latest_status(out/'status.json')
            if s.get('state')!=last:
                last=s.get('state');print('Verification state:',last,flush=True)
            if predicate(s):return s
            if process.poll() is not None:raise RuntimeError('Verification supervisor exited: '+str(s))
            time.sleep(.25)
        raise TimeoutError('Bounded comparison verification deadline')
    with (out/'supervisor-console.log').open('w') as log,(out/'supervisor-error.log').open('w') as err:
        process=subprocess.Popen([sys.executable,'-u','-m','vgc_pipeline.compare5_supervisor','--config',str(profile)],cwd=ROOT,
            stdout=log,stderr=err,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            paused=wait(lambda s:s.get('state')=='paused' and s.get('scheduled_pause_applied'))
            completed=paused['summary']['completed_games'];assert completed>0
            assert process.poll() is None and paused['simulator_processes']==0
            time.sleep(3)
            held=latest_status(out/'status.json');assert held['summary']['completed_games']==completed
            assert process.poll() is None
            manual_control(out,'resume',cfg['pause_at_unix'],time.time())
            resumed=wait(lambda s:s.get('session_completed_games',0)>paused['session_completed_games']+6 and s.get('state')=='comparing')
            manual_control(out,'stop',cfg['pause_at_unix'],time.time());stopped=wait(lambda s:s.get('state')=='stopped')
            process.wait(timeout=20);assert process.returncode==0
            for entry in cfg['models'].values():assert digest(ROOT/entry['path'])==entry['sha256']==digest(ROOT/entry['source'])
            final=latest_status(out/'status.json')
            assert final['summary']['completed_games']>completed and final['simulator_processes']==0
            result={'state':'passed','scheduled_pause_acknowledged':True,'process_remained_alive_while_paused':True,
                'node_workers_released_during_pause':True,'completed_results_stable_while_paused':True,
                'manual_resume_after_deadline_advanced_results':True,'all_six_checkpoint_copies_and_sources_unchanged':True,
                'optimizer_updates':stopped['optimizer_updates'],'games_at_pause':completed,
                'games_after_resume':final['summary']['completed_games'],'seconds':round(time.monotonic()-began,2)}
            atomic_json(out/'verification.json',result);print(json.dumps(result,indent=2),flush=True)
        finally:
            if process.poll() is None:
                manual_control(out,'stop',cfg['pause_at_unix'],time.time())
                try:process.wait(timeout=45)
                except subprocess.TimeoutExpired:process.terminate();process.wait(timeout=10)


if __name__=='__main__':main()
