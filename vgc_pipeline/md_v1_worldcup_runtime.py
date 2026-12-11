"""Initialization for the separately pinned M-D simulator and immutable source manifest."""
import hashlib
import json
import random
import signal
import subprocess
import time
from . import __main__ as base
from .resources import apply_limits,ResourceMonitor,DutyCycle
from .storage import atomic_json,latest_status


def initialize_md(trainer,config):
    import torch
    import msvcrt
    if config['mode']=='ots' and not latest_status(base.ROOT/'artifacts/md-v1-cts-20261208/status.json').get('optimizer_updates',0):
        raise RuntimeError('CTS must train first, as explicitly requested')
    trainer.config=config;trainer.validation_only=False;trainer.torch=torch
    base.RUN.mkdir(parents=True,exist_ok=True)
    trainer.md_global_lock=(base.ROOT/'artifacts/md-v1-training.lock').open('a+b');trainer.md_global_lock.seek(0)
    try:msvcrt.locking(trainer.md_global_lock.fileno(),msvcrt.LK_NBLCK,1)
    except OSError:raise RuntimeError('Another M-D version already holds the global training lock')
    trainer.lock_file=(base.RUN/'run.lock').open('a+b');trainer.lock_file.seek(0)
    try:msvcrt.locking(trainer.lock_file.fileno(),msvcrt.LK_NBLCK,1)
    except OSError:raise RuntimeError('A trainer already holds this run lock')
    trainer.job=apply_limits(config['resources'])
    torch.set_num_threads(config['resources']['torch_threads']);torch.set_num_interop_threads(1)
    if not torch.cuda.is_available():raise RuntimeError('CUDA required for this profile')
    fraction=config['resources']['torch_vram_gib']*1024**3/torch.cuda.get_device_properties(0).total_memory
    if not 0<fraction<1:raise ValueError('Invalid VRAM budget')
    torch.cuda.set_per_process_memory_fraction(fraction,0);trainer.device='cuda'
    torch.manual_seed(config['seed']);random.seed(config['seed']);trainer.rng=random.Random(config['seed'])
    trainer.monitor=ResourceMonitor(config['resources'],base.ROOT);trainer.monitor.start()
    trainer.duty=DutyCycle(config['resources']['gpu_work_duty_fraction']);trainer.bridge=None
    trainer.games=trainer.decisions=trainer.updates=trainer.evaluation_count=trainer.failures=trainer.validation_games=0
    trainer.last_loss=trainer.last_evaluation=trainer.last_choice=trainer.last_checkpoint=None
    trainer.unavailable_choices=0;trainer.started=time.monotonic();trainer.last_status=0
    trainer.telemetry_write_errors=0;trainer.last_telemetry_warning=-float('inf');trainer.last_checkpoint_decisions=0
    trainer.config_hash=hashlib.sha256(json.dumps(config,sort_keys=True).encode()).hexdigest()
    simulator=(base.ROOT/config['simulator_directory']).resolve();simulator.relative_to(base.ROOT/'vendor')
    trainer.source_commit=subprocess.check_output(['git','-C',str(simulator),'rev-parse','HEAD'],text=True).strip()
    if trainer.source_commit!=config['simulator_commit']:raise RuntimeError('M-D simulator commit mismatch')
    trainer.restore();trainer.session_start_decisions=trainer.decisions
    signal.signal(signal.SIGINT,lambda *_:atomic_json(base.CONTROL,{'action':'stop'}))
    signal.signal(signal.SIGTERM,lambda *_:atomic_json(base.CONTROL,{'action':'stop'}))


def transfer_weights(model,state):
    model.load_state_dict(state,strict=True)
    return {'copied':'All parameters from the matching M-C information format','optimizer':'Fresh Adam for changed rules',
            'trainable':'All parameters','previous_optimizer_imported':False}


def write_manifest(trainer,encoding):
    sources=['vgc_pipeline/md_v1_worldcup.py','vgc_pipeline/md_v1_worldcup_runtime.py','vgc_pipeline/md_v1_worldcup_supervisor.py',
        'vgc_pipeline/model5.py','vgc_pipeline/model6.py','vgc_pipeline/stage5.py','vgc_pipeline/stage2.py',
        'vgc_pipeline/__main__.py','vgc_pipeline/model3.py','vgc_pipeline/resources.py','vgc_pipeline/storage.py','vgc_pipeline/bridge.py',
        'tools/tactics_md_v1.cjs','tools/features_v5.cjs','tools/features_v6.cjs','tools/features_v2_corrected.cjs',
        'tools/features_v2.cjs','tools/features_v4.cjs','tools/preview_v4.cjs','tools/preview_v5.cjs','tools/tactics_v3.cjs',
        'tools/mechanics_v5.cjs','tools/beliefs_v5.cjs','tools/ots_v6.cjs','data/md-v1-worldcup-20261209/priors.json',
        'tools/md_v1_cts_worldcup_bridge.cjs',trainer.config['validation_schedule']]
    simulator=base.ROOT/trainer.config['simulator_directory']
    sources.extend(str(p.relative_to(base.ROOT)).replace('\\','/') for folder in ('sim','data','config')
                   for p in (simulator/folder).rglob('*.ts'))
    sources.extend(str(p.relative_to(base.ROOT)).replace('\\','/') for folder in ('dist/sim','dist/data','dist/config')
                   for p in (simulator/folder).rglob('*.js'))
    manifest={'encoding':encoding,'config_hash':trainer.config_hash,'simulator_commit':trainer.source_commit,
        'source_sha256':{name:hashlib.sha256((base.ROOT/name).read_bytes()).hexdigest() for name in sorted(sources)}}
    previous=base.load_json(base.RUN/'implementation.json')
    if previous and previous!=manifest:raise RuntimeError('M-D implementation changed; explicit migration required')
    atomic_json(base.RUN/'implementation.json',manifest)
