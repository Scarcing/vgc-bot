"""Real bounded pause/resume/stop smoke check; child owns its normal resource Job."""
import json
from pathlib import Path
import subprocess
import sys
import time

ROOT=Path(__file__).resolve().parents[1];sys.path.insert(0,str(ROOT))
from vgc_pipeline.storage import atomic_json,latest_status


def main():
    cfg=json.loads((ROOT/'configs/stage4.json').read_text())
    cfg.update(run_directory='artifacts/stage4-control-check',maximum_session_seconds=90,parallel_battles=4)
    config=ROOT/'configs/stage4-control-check.json';atomic_json(config,cfg)
    run=ROOT/cfg['run_directory']
    if run.exists():raise RuntimeError('Keep earlier control checks; use a new run directory')
    run.mkdir(parents=True);began=time.monotonic()
    def wait(predicate):
        while time.monotonic()-began<75:
            state=latest_status(run/'status.json')
            if predicate(state):return state
            if process.poll() is not None:raise RuntimeError('Trainer exited before control acknowledgement: '+str(state))
            time.sleep(.2)
        raise TimeoutError('Control-check deadline')
    with (run/'console.log').open('w') as log,(run/'error.log').open('w') as err:
        process=subprocess.Popen([sys.executable,'-u','-m','vgc_pipeline.stage4','run','--config',str(config),'--deadline',str(time.time()+85)],
            cwd=ROOT,stdout=log,stderr=err,creationflags=subprocess.CREATE_NO_WINDOW)
        try:
            initial=wait(lambda s:s.get('optimizer_updates',0)>0)
            atomic_json(run/'control.json',{'action':'pause','requested_at':time.time()})
            paused=wait(lambda s:s.get('state')=='paused')
            time.sleep(1.2);assert latest_status(run/'status.json')['optimizer_updates']==paused['optimizer_updates']
            atomic_json(run/'control.json',{'action':'run','requested_at':time.time()})
            resumed=wait(lambda s:s.get('optimizer_updates',0)>paused['optimizer_updates'])
            atomic_json(run/'control.json',{'action':'stop','requested_at':time.time()})
            stopped=wait(lambda s:s.get('state')=='stopped');process.wait(timeout=20)
            assert process.returncode==0
            result={'pause_acknowledged':True,'updates_frozen_while_paused':True,'resume_advanced_updates':True,'stop_checkpointed':Path(stopped['last_checkpoint']).exists(),
                    'initial_updates':initial['optimizer_updates'],'resumed_updates':resumed['optimizer_updates'],'clean_exit':True,'seconds':round(time.monotonic()-began,2)}
            atomic_json(ROOT/'research/stage4-controls.json',result);print(json.dumps(result,indent=2))
        finally:
            if process.poll() is None:
                atomic_json(run/'control.json',{'action':'stop'})
                process.wait(timeout=90)


if __name__=='__main__':main()
