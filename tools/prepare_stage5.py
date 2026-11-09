"""Preserve the comparison baseline and prepare a separate authorized stage-five run."""
from datetime import datetime
import hashlib
import json
from pathlib import Path
import shutil
import sys

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from vgc_pipeline.storage import atomic_json


def main():
    out=ROOT/'artifacts/stage5-20261030';cfg_path=ROOT/'configs/stage5-20261030.json'
    if out.exists() or cfg_path.exists():raise RuntimeError('Preserve existing run; preparation is one-time')
    source=ROOT/'artifacts/stage4-window-20261024/checkpoint-01075352-00134932.pt'
    expected='7d1b1ad96e26388c571ea6991ea4c60b5d9ef4927071338ef6cc308b39bb9e6f'
    digest=lambda p:hashlib.sha256(p.read_bytes()).hexdigest()
    assert digest(source)==expected,'Baseline fingerprint changed'
    historical=json.loads((source.parent/'implementation.json').read_text())
    for name,value in historical['source_sha256'].items():
        assert digest(ROOT/name)==value, f'Historical implementation changed: {name}'
    cfg=json.loads((ROOT/'configs/stage4-window-20261024.json').read_text())
    cfg.update(schema=5,stage='stage5_corrected_input_tactical_preview',seed=51030,
        run_directory='artifacts/stage5-20261030',initial_checkpoint='artifacts/stage5-20261030/baseline-stage4.pt',
        initial_checkpoint_sha256=expected,teacher_decisions=0,pilot_training_decisions=200000000,
        maximum_session_seconds=259200,window_end_unix=int(datetime.fromisoformat('2026-11-02T08:00:00+08:00').timestamp()),
        evaluation_seed=202610305,evaluation_games=160,maximum_restarts=12,
        window_controller_sha256=digest(ROOT/'vgc_pipeline/stage5_supervisor.py'))
    cfg['model'].update(observation_dim=3241,action_dim=532)
    cfg['git_executable']='C:/Users/Rafi/AppData/Local/GitHubDesktop/app-3.6.7/resources/app/git/cmd/git.exe'
    cfg['training'].update(learning_rate=.00008,teacher_aux_coefficient=.015,teacher_aux_decay_decisions=3000000,
        entropy_coefficient=.012,opponent_mixture={'self':.4,'historical':.25,'baseline4':.25,'tactical':.1})
    cfg['curriculum']={'fraction':.4,'themes':['conversion','anti_steel','switch_pressure','varied_hp'],
        'forced_preview_excluded_from_ppo':True,'terminal_win_loss_reward':True}
    cfg['preview_teacher']={'initial_contexts':4,'seeds':4,'contexts_keep':128,'refresh_every_decisions':100000,
        'updates_per_batch':1,'batch_contexts':4,'temperature':.12,'coefficient':.12}
    out.mkdir();shutil.copy2(source,out/'baseline-stage4.pt')
    assert digest(out/'baseline-stage4.pt')==expected
    shutil.copy2(ROOT/cfg['corpus_path'],out/'corpus.json')
    atomic_json(cfg_path,cfg)
    atomic_json(out/'preparation.json',{'state':'prepared_not_started','window_end_hkt':'2026-11-02 08:00 +08:00',
        'baseline_source':str(source),'baseline_sha256':expected,'baseline_copy':str(out/'baseline-stage4.pt'),
        'historical_source_fingerprints_verified':True,'hardware_limits_unchanged':True,
        'new_optimizer':True,'actor_encoding_changed':True,'external_battles_enabled':False,
        'corpus_sha256':digest(out/'corpus.json'),'train_teams':472,'validation_teams':38,'test_teams':38})
    print(json.dumps({'run':str(out),'deadline':cfg['window_end_unix'],'baseline_sha256':expected}))


if __name__=='__main__':main()
