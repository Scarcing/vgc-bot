"""Export an inference-only bundle from the explicitly selected Stage 5 Final."""
import hashlib
import json
from pathlib import Path
import torch

ROOT = Path(__file__).resolve().parents[1]
SOURCE = ROOT / 'artifacts/stage5-20261030/checkpoint-00845824-00158619.pt'
EXPECTED = 'eafc2389dd6d372a0eb80392838ab76153a62518348de94fea73cf3b15dd201e'


def export():
    if hashlib.sha256(SOURCE.read_bytes()).hexdigest() != EXPECTED:
        raise RuntimeError('Stage 5 Final hash mismatch')
    saved = torch.load(SOURCE, map_location='cpu', weights_only=False)
    implementation = json.loads((SOURCE.parent / 'implementation.json').read_text())
    for name, sha in implementation['source_sha256'].items():
        if hashlib.sha256((ROOT / name).read_bytes()).hexdigest() != sha:
            raise RuntimeError('Training implementation changed: ' + name)
    out = ROOT / 'artifacts/serving-stage5'
    out.mkdir(parents=True, exist_ok=True)
    torch.save({'encoding': saved['encoding'], 'model_config': saved['config']['model'], 'policy': saved['policy']}, out / 'weights.pt')
    corpus = json.loads((ROOT / saved['config']['corpus_path']).read_text())
    teams = list({t['packed']: {'id': t['id'], 'packed': t['packed'], 'paste': t['paste']} for t in corpus['train']}.values())
    (out / 'teams.json').write_text(json.dumps(teams), encoding='utf-8')
    paths = [out / 'weights.pt', out / 'teams.json'] + list((ROOT / 'tools').glob('*.cjs')) + [ROOT / 'vgc_pipeline/model5.py', ROOT / 'vgc_pipeline/web_policy5.py']
    manifest = {'variant': 'Frozen Stage 5 Final', 'source_sha256': EXPECTED, 'encoding': saved['encoding'],
                'weights': 'artifacts/serving-stage5/weights.pt', 'teams': 'artifacts/serving-stage5/teams.json',
                'training_teams': len(teams), 'sha256': {p.relative_to(ROOT).as_posix(): hashlib.sha256(p.read_bytes()).hexdigest() for p in paths}}
    (out / 'manifest.json').write_text(json.dumps(manifest, indent=2), encoding='utf-8')
    print(json.dumps({'teams': len(teams), 'weights_bytes': (out / 'weights.pt').stat().st_size, 'source_sha256': EXPECTED}))


if __name__ == '__main__':
    export()
